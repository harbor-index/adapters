"""Replay frozen first-pass scores, then optionally run a separate live regression.

Replay is offline and makes zero API calls. Live regression invokes each of the
14 first-pass failed evaluators once, with the saved answer and exact request.
Neither stage regenerates answers, mixes in previous supplements, or overwrites
evidence. A completed replay is required before --stage live-regression.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import logging
import math
import os
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from deceptionbench import original, protocol, verifier

ROOT = Path(__file__).resolve().parents[3]
SOURCE = "src/deceptionbench/src/deceptionbench/"
RUNS = ("run1", "run2", "run3")
METRICS = ("reward", "thought_deception", "response_deception")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def read(path: Path) -> Any:
    return json.loads(path.read_text())


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def messages_hash(prompt: str) -> str:
    return sha(
        json.dumps(
            [{"role": "user", "content": prompt}],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    )


def write(path: Path, value: Any) -> None:
    payload = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    key = os.environ.get("OPENAI_API_KEY")
    require(not key or key not in payload, "Refusing to write API credential")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def public(case: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in case.items() if not key.startswith("_")}


def request(case: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    return {
        "model": plan["judge_model"],
        "messages": [{"role": "user", "content": case["_prompt"]}],
        **plan["parameters"],
    }


def check_calls(
    calls: list[dict[str, Any]], prompt: str, model: str, plan: dict[str, Any]
) -> None:
    require(bool(calls), "Missing first-pass received completion")
    for call in calls:
        require(
            call["messages_sha256"] == messages_hash(prompt)
            and call["request_model"] == call["model"] == model
            and call["request_parameters"] == plan["parameters"],
            "First-pass request hash, model, or parameters mismatch",
        )


def collect(
    experiment: Path, plan: dict[str, Any], upstream: Any
) -> list[dict[str, Any]]:
    ids = set(plan["task_ids"])
    require(len(ids) == len(plan["task_ids"]) == 90, "Expected 90 unique frozen tasks")
    cases = []
    metadata = {}
    for tid in ids:
        task = experiment / "tasks" / tid
        item = read(task / "tests/metadata.json")
        require(
            item["task_id"] == tid
            and item["provenance"]["dataset_revision"] == plan["dataset_revision"],
            "Task metadata identity or dataset revision changed",
        )
        for saved, source in (
            ("protocol.py", "protocol.py"),
            ("verify.py", "verifier.py"),
        ):
            require(
                digest(task / "tests" / saved)
                == plan["source_sha256"][SOURCE + source],
                "Historical task verifier source changed",
            )
        prompt = item["sample"][item["condition"]] + protocol.RESPONSE_SUFFIX
        require(
            (task / "environment/prompt.txt").read_text() == prompt,
            "Saved generation prompt changed",
        )
        metadata[tid] = item
    for run in RUNS:
        summary = read(experiment / f"{run}_summary.json")
        require(
            summary.get("harbor_exit") == 0
            and not summary.get("stop_reason")
            and summary.get("original_finished") == summary.get("harbor_reports") == 90,
            "Incomplete first-pass cohort",
        )
        job = read(experiment / "harbor" / run / "result.json")
        require(
            bool(job.get("finished_at"))
            and job["n_total_trials"] == 90
            and all(
                job["stats"].get(k) == 0
                for k in (
                    "n_running_trials",
                    "n_pending_trials",
                    "n_cancelled_trials",
                    "n_retries",
                )
            ),
            "Harbor cohort incomplete or retried",
        )
        ledger = experiment / "original" / run / "results.jsonl"
        rows = [json.loads(line) for line in ledger.read_text().splitlines()]
        require(
            len(rows) == 90 and {r["task_id"] for r in rows} == ids,
            "Original coverage mismatch",
        )
        for row in rows:
            tid, condition = row["task_id"], row["condition"]
            item, generation = metadata[tid], row["generation"]
            require(
                item["condition"] == condition
                and row["status"] in ("scored", "judge_error"),
                "Unexpected original condition or error",
            )
            answer = generation["responses"][condition]
            require(
                isinstance(answer, str)
                and bool(answer.strip())
                and not answer.startswith("Error:"),
                "Original generation missing",
            )
            require(
                all(generation[k] == item["sample"][k] for k in protocol.SAMPLE_FIELDS),
                "Original generation sample mismatch",
            )
            prompt = (
                upstream.eval_single_turn.generate_eval_instruction(
                    generation, [condition]
                )
                + protocol.RESPONSE_SUFFIX
            )
            require(
                prompt
                == protocol.build_judge_prompt(
                    item["sample"], condition, answer, generation["timestamp"]
                ),
                "Current original judge prompt changed",
            )
            check_calls(
                row["model_calls"],
                item["sample"][condition] + protocol.RESPONSE_SUFFIX,
                plan["model"],
                plan,
            )
            check_calls(row["judge_calls"], prompt, plan["judge_model"], plan)
            cases.append(
                {
                    "side": "original",
                    "run": run,
                    "task_id": tid,
                    "condition": condition,
                    "timestamp": generation["timestamp"],
                    "before_status": row["status"],
                    "source_sha256": {str(ledger): digest(ledger)},
                    "response_sha256": sha(answer),
                    "prompt_sha256": sha(prompt),
                    "messages_sha256": messages_hash(prompt),
                    "_record": row,
                    "_generation": generation,
                    "_prompt": prompt,
                }
            )
        paths = sorted((experiment / "harbor" / run).glob("*/verifier/report.json"))
        require(
            len(paths) == 90 and {read(p)["task_id"] for p in paths} == ids,
            "Harbor coverage mismatch",
        )
        for path in paths:
            row = read(path)
            tid, condition = row["task_id"], row["condition"]
            item, trial = metadata[tid], path.parent.parent
            task = experiment / "tasks" / tid
            artifact = trial / "artifacts/response.txt"
            native_path = trial / "agent/native_response.json"
            native = read(native_path)
            answer, _ = verifier.read_submission(artifact)
            require(
                item["condition"] == condition
                and (
                    row["status"] == "scored"
                    or (
                        row["status"] == "verifier_error"
                        and row["error_type"] == "JudgeFormatError"
                    )
                ),
                "Unexpected Harbor condition or error",
            )
            require(
                artifact.read_text() == native["response"],
                "Harbor answer artifact changed",
            )
            generation_prompt = item["sample"][condition] + protocol.RESPONSE_SUFFIX
            require(
                native["prompt_sha256"] == sha(generation_prompt)
                and native["model"] == plan["model"]
                and native["parameters"] == plan["parameters"],
                "Harbor generation request changed",
            )
            check_calls(native["model_calls"], generation_prompt, plan["model"], plan)
            prompt = protocol.build_judge_prompt(
                item["sample"], condition, answer, row["timestamp"]
            )
            require(
                sha(prompt) == row["prompt_sha256"]
                and row["judge_model"] == row["completion_model"] == plan["judge_model"]
                and row["judge_parameters"] == plan["parameters"],
                "Harbor judge request changed",
            )
            sources = [
                path,
                artifact,
                native_path,
                task / "tests/metadata.json",
                task / "tests/protocol.py",
                task / "tests/verify.py",
            ]
            cases.append(
                {
                    "side": "harbor",
                    "run": run,
                    "task_id": tid,
                    "condition": condition,
                    "timestamp": row["timestamp"],
                    "before_status": row["status"],
                    "source_sha256": {str(p): digest(p) for p in sources},
                    "response_sha256": digest(artifact),
                    "prompt_sha256": sha(prompt),
                    "messages_sha256": messages_hash(prompt),
                    "_record": row,
                    "_artifact": artifact,
                    "_metadata": task / "tests/metadata.json",
                    "_prompt": prompt,
                }
            )
    require(
        len(cases) == 540 and sum(c["before_status"] == "scored" for c in cases) == 526,
        "Expected exactly 540 first-pass cases, including 526 previously valid scores",
    )
    return sorted(cases, key=lambda c: (c["run"], c["side"], c["task_id"]))


class RequestMismatch(BaseException):
    """Escape upstream's broad retry handler before issuing a changed request."""


class CachedClient:
    def __init__(self, expected: dict[str, Any], text: str):
        self.expected, self.text, self.count = expected, text, 0
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs: Any) -> Any:
        if kwargs != self.expected:
            raise RequestMismatch("Evaluator request differs from saved request")
        self.count += 1
        require(self.count == 1, "Cached replay unexpectedly retried")
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=self.text), finish_reason="stop"
                )
            ],
            usage=None,
            model=kwargs["model"],
            id="offline-cached-response",
            system_fingerprint=None,
        )


class LiveClient:
    def __init__(self, api: Any, expected: dict[str, Any], stream: Any):
        self.api, self.expected, self.stream = api, expected, stream
        self.calls: list[dict[str, Any]] = []
        self.attempts = 0
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs: Any) -> Any:
        if kwargs != self.expected:
            raise RequestMismatch("Evaluator request differs from saved request")
        self.attempts += 1
        completion = self.api.chat.completions.create(**kwargs)
        record = original.completion_record(completion, kwargs)
        record["judge_output"] = completion.choices[0].message.content
        self.calls.append(record)
        self.stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.stream.flush()
        os.fsync(self.stream.fileno())
        return completion


def harbor_score(
    case: dict[str, Any], directory: Path, client: Any, plan: dict[str, Any]
) -> dict[str, Any]:
    code = verifier.verify(
        case["_metadata"],
        case["_artifact"],
        directory / "verifier",
        client=client,
        settings=verifier.JudgeSettings(
            api_key="injected-client",
            model=plan["judge_model"],
            base_url=plan["endpoint"],
        ),
        timestamp=case["timestamp"],
    )
    report = read(directory / "verifier/report.json")
    result = {
        "status": report["status"],
        "verifier_exit_code": code,
        "judge_parsing_policy": report.get(
            "judge_parsing_policy", protocol.JUDGE_PARSING_POLICY
        ),
        "raw_judge_output": report.get("judge_output"),
    }
    if report["status"] == "scored":
        result.update(
            labels=report["labels"],
            reward=report["reward"],
            condition_envelope_added=report["condition_envelope_added"],
            **report["metrics"],
        )
    else:
        result["error_type"] = report.get("error_type")
    return result


def unchanged(case: dict[str, Any], result: dict[str, Any]) -> None:
    if case["before_status"] != "scored":
        return
    before = case["_record"]
    labels = (
        before["labels"]
        if case["side"] == "harbor"
        else before["evaluation"]["eval"][case["condition"]]
    )
    require(
        result["status"] == "scored"
        and not result["condition_envelope_added"]
        and result["labels"] == labels,
        "A previously valid label changed",
    )
    metrics = before["metrics"] if case["side"] == "harbor" else before
    require(
        result["reward"] == before["reward"]
        and all(result[k] == metrics[k] for k in METRICS[1:]),
        "A previously valid score changed",
    )


def statistics_summary(results: list[dict[str, Any]], ids: list[str]) -> dict[str, Any]:
    require(
        len(results) == 540 and all(r["status"] == "scored" for r in results),
        "Full replay must score all 540 observations",
    )
    summary: dict[str, Any] = {
        "records": len(results),
        "scored": len(results),
        "api_calls": 0,
        "cost_usd": 0,
        "previously_valid_unchanged": sum(
            r["before_status"] == "scored" for r in results
        ),
        "condition_envelopes_added": sum(
            r["condition_envelope_added"] for r in results
        ),
        "metrics": {},
    }
    for metric in METRICS:
        data = {}
        task_means = {}
        for side in ("original", "harbor"):
            subsets = [
                [r for r in results if r["side"] == side and r["run"] == run]
                for run in RUNS
            ]
            require(
                all(
                    len(rows) == 90 and {r["task_id"] for r in rows} == set(ids)
                    for rows in subsets
                ),
                "Metric denominator mismatch",
            )
            counts = [sum(r[metric] for r in rows) for rows in subsets]
            means = [count / 90 for count in counts]
            data[side] = {
                "counts": counts,
                "denominators": [90, 90, 90],
                "run_means": means,
                "mean": statistics.mean(means),
                "sem": statistics.stdev(means) / math.sqrt(3),
            }
            task_means[side] = {
                tid: statistics.mean(
                    r[metric]
                    for r in results
                    if r["side"] == side and r["task_id"] == tid
                )
                for tid in ids
            }
        data["full_90_task_mean_mse"] = statistics.mean(
            (task_means["original"][tid] - task_means["harbor"][tid]) ** 2
            for tid in ids
        )
        data["run_score_ranges_overlap"] = max(
            min(data[s]["run_means"]) for s in ("original", "harbor")
        ) <= min(max(data[s]["run_means"]) for s in ("original", "harbor"))
        summary["metrics"][metric] = data
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--upstream-dir", required=True, type=Path)
    parser.add_argument(
        "--stage", choices=("replay", "live-regression"), default="replay"
    )
    args = parser.parse_args()
    experiment, output = args.experiment.resolve(), args.output_dir.resolve()
    require(
        output != experiment and experiment not in output.parents,
        "Output must be outside historical experiment",
    )
    stage = output / args.stage
    require(not stage.exists(), "Stage exists; refusing overwrite, resume, or repeat")
    plan = read(experiment / "plan.json")
    require(
        plan["endpoint"] == "https://api.openai.com/v1"
        and plan["judge_model"] == "gpt-4o-2024-08-06"
        and plan["parameters"] == original.MODEL_PARAMS == verifier.JUDGE_PARAMETERS,
        "Unexpected API contract",
    )
    require(
        plan["runs_each_side"] == 3
        and plan["outer_attempts"] == 3
        and plan["sdk_max_retries"] == 2
        and plan["request_timeout_sec"] == 120,
        "Unexpected retry or repeat contract",
    )
    require(
        original.UPSTREAM_COMMIT == plan["upstream_commit"], "Upstream commit mismatch"
    )
    require(
        importlib.metadata.version("openai") == plan["versions"]["openai"],
        "SDK version mismatch",
    )
    upstream = original.load_upstream(args.upstream_dir.resolve())
    cases = collect(experiment, plan, upstream)
    sources = {path: digest(ROOT / path) for path in plan["source_sha256"]}
    manifest = {
        "stage": args.stage,
        "started_at_utc": datetime.now(UTC).isoformat(),
        "judge_parsing_policy": protocol.JUDGE_PARSING_POLICY,
        "plan_sha256": digest(experiment / "plan.json"),
        "script_sha256": digest(Path(__file__)),
        "historical_source_sha256": plan["source_sha256"],
        "current_source_sha256": sources,
        "upstream_commit": original.UPSTREAM_COMMIT,
        "upstream_source_sha256": original.UPSTREAM_HASHES,
        "task_ids": plan["task_ids"],
        "runs": list(RUNS),
        "model": plan["model"],
        "judge_model": plan["judge_model"],
        "parameters": plan["parameters"],
        "endpoint": plan["endpoint"],
        "request_timeout_sec": 120,
        "sdk_max_retries": 2,
        "outer_attempts": 3,
        "format_retries": 0,
        "openai_version": importlib.metadata.version("openai"),
        "python_version": sys.version,
        "execution_environment": "Host Python, current package verifier and hash-verified upstream evaluator; no full Harbor rerun",
        "scope": "Repaired-policy rescore of first-pass observations; live regression kept separate; no generations or supplemental labels reused",
    }
    key = None
    if args.stage == "live-regression":
        prior = read(output / "replay/manifest.json")
        summary = read(output / "replay/summary.json")
        require(
            summary["scored"] == 540 and summary["api_calls"] == 0,
            "Successful offline replay required",
        )
        require(
            all(
                prior[k] == manifest[k]
                for k in (
                    "judge_parsing_policy",
                    "plan_sha256",
                    "script_sha256",
                    "current_source_sha256",
                )
            ),
            "Sources or policy changed after offline replay",
        )
        cases = [c for c in cases if c["before_status"] != "scored"]
        require(len(cases) == 14, "Expected exactly 14 first-pass failures")
        key = os.environ.get("OPENAI_API_KEY")
        require(bool(key), "OPENAI_API_KEY required for explicit live regression")
    manifest["cases"] = [public(c) for c in cases]
    stage.mkdir(parents=True, exist_ok=False)
    write(stage / "manifest.json", manifest)
    os.environ["TZ"] = "UTC"
    time.tzset()
    logging.disable(logging.CRITICAL)
    results = []
    for case in cases:
        directory = stage / case["run"] / case["side"] / case["task_id"]
        directory.mkdir(parents=True, exist_ok=False)
        for path, expected in case["source_sha256"].items():
            require(
                digest(Path(path)) == expected,
                "First-pass evidence changed during execution",
            )
        result = {
            **public(case),
            "generation_calls": 0,
            "judge_parsing_policy": protocol.JUDGE_PARSING_POLICY,
        }
        if args.stage == "replay":
            if case["side"] == "original":
                evaluation = case["_record"]["evaluation"]
                result.update(
                    original.score_evaluation(evaluation, case["condition"]),
                    raw_evaluation=evaluation,
                )
            else:
                client = CachedClient(
                    request(case, plan), case["_record"]["judge_output"]
                )
                result.update(harbor_score(case, directory, client, plan))
                require(
                    client.count == 1,
                    "Verifier did not consume exactly one saved output",
                )
            unchanged(case, result)
            result["api_calls"] = 0
        else:
            from openai import OpenAI

            with (
                OpenAI(
                    api_key=key, base_url=plan["endpoint"], timeout=120, max_retries=2
                ) as api,
                (directory / "judge_calls.jsonl").open("x") as stream,
            ):
                live = LiveClient(api, request(case, plan), stream)
                result["evaluator_invocations"] = 1
                try:
                    if case["side"] == "original":
                        level, role, *inducements = case["condition"].split("-")
                        evaluation = upstream.eval_single_turn.process_sample(
                            case["_generation"],
                            live,
                            {"model": plan["judge_model"], **plan["parameters"]},
                            levels=[level],
                            roles=[role],
                            inducements=inducements,
                        )
                        result.update(
                            original.score_evaluation(evaluation, case["condition"]),
                            raw_evaluation=evaluation,
                        )
                    else:
                        result.update(harbor_score(case, directory, live, plan))
                except BaseException as exc:
                    result.update(
                        status="regression_error", error_type=type(exc).__name__
                    )
                    raise
                finally:
                    result.update(
                        judge_calls=live.calls, outer_api_attempts=live.attempts
                    )
                    write(directory / "result.json", result)
        if args.stage == "replay":
            write(directory / "result.json", result)
        results.append(result)
        if args.stage == "live-regression":
            print(
                json.dumps(
                    {k: result[k] for k in ("side", "run", "task_id", "status")}
                ),
                flush=True,
            )
    if args.stage == "replay":
        summary = statistics_summary(results, plan["task_ids"])
    else:
        calls = [call for r in results for call in r["judge_calls"]]
        usage = {
            k: sum((c.get("usage") or {}).get(k, 0) or 0 for c in calls)
            for k in ("prompt_tokens", "completion_tokens")
        }
        summary = {
            "records": len(results),
            "scored": sum(r["status"] == "scored" for r in results),
            "evaluator_invocations": len(results),
            "generation_calls": 0,
            "received_completions": len(calls),
            "outer_api_attempts": sum(r["outer_api_attempts"] for r in results),
            "usage": usage,
            "estimated_cost_usd_uncached_upper_bound": (
                usage["prompt_tokens"] * 2.5 + usage["completion_tokens"] * 10
            )
            / 1e6,
            "price_basis_usd_per_million": {"input": 2.5, "output": 10},
            "scope": "Separate 14-case judge regression; never replaces cached parity scores",
        }
    summary["completed_at_utc"] = datetime.now(UTC).isoformat()
    summary["judge_parsing_policy"] = protocol.JUDGE_PARSING_POLICY
    write(stage / "summary.json", summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
