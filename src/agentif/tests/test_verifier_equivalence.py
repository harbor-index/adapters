"""Verifier equivalence with upstream on frozen replies, using a mocked judge (no paid calls).

Upstream side: the unmodified 1.evaluation_api.py CLI, invoked with the flags batch_eval.py
passes for the gpt-5.6-luna judge, over all 707 frozen predictions.
Harbor side: each generated task's tests/agentif_verify.py on the same reply.

With the "yesno" judge every per-constraint score and null reason must match, and upstream
compute_accuracy over the Harbor results must equal upstream's own accuracy.json.
With the "faulty" judge, a task must end as an evaluation error exactly when upstream recorded
a judge failure on it, and match upstream otherwise.
"""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from conftest import TESTS_DIR, UPSTREAM_CODE, frozen_response
from mock_openai import MockOpenAI

from agentif.adapter import task_id_for
from agentif.aggregate import load_evaluation_module

JUDGE_FLAGS = [
    "--llm_backbone",
    "gpt-5.6-luna",
    "--temperature",
    "1.0",
    "--max_tokens",
    "8192",
    "--reasoning_effort",
    "medium",
]


def run_upstream(records, indices, eval_json: Path, base_url: str, work: Path) -> dict[int, dict]:
    preds = []
    for i in indices:
        vert = json.loads(json.dumps(records[i]))
        vert["output"] = {"content": frozen_response(i, records[i])}
        vert["_frozen_index"] = i  # carried through by upstream untouched; used only to match rows
        preds.append(vert)
    pred_file = work / "pred" / "eval.json"
    pred_file.parent.mkdir(parents=True)
    pred_file.write_text(json.dumps(preds, ensure_ascii=False), encoding="utf-8")
    reference = eval_json if len(indices) == len(records) else "none"
    cmd = [
        sys.executable,
        str(TESTS_DIR / "run_upstream_cli.py"),
        str(UPSTREAM_CODE / "1.evaluation_api.py"),
        "--input_file",
        str(pred_file),
        "--output_dir",
        str(work / "scores"),
        "--reference_file",
        str(reference),
        "--llm_url",
        base_url,
        "--api_key",
        "mock",
        # One worker: with several, upstream's worker processes race on the shared pickle judge
        # cache and record successful judge calls as judge_null (see README, Notes & Caveats).
        "--cache",
        str(work / "judge.pkl"),
        "--num_workers",
        "1",
        "--log_dir",
        str(work / "logs"),
        *JUDGE_FLAGS,
    ]
    subprocess.run(cmd, check=True, cwd=work, capture_output=True, text=True)
    results = json.loads((work / "scores" / "eval" / "results.json").read_text(encoding="utf-8"))
    by_index = {r["_frozen_index"]: r for r in results}
    assert sorted(by_index) == sorted(indices)
    accuracy = json.loads((work / "scores" / "eval" / "accuracy.json").read_text(encoding="utf-8"))
    return {"by_index": by_index, "accuracy": accuracy}


def run_harbor_verifier(tasks_dir: Path, records, index: int, base_url: str, work: Path) -> dict:
    task = tasks_dir / task_id_for(index)
    response = work / "responses" / f"{index}.txt"
    response.parent.mkdir(parents=True, exist_ok=True)
    response.write_text(frozen_response(index, records[index]), encoding="utf-8")
    log_dir = work / "verifier" / str(index)
    proc = subprocess.run(
        [
            sys.executable,
            str(task / "tests" / "agentif_verify.py"),
            "--reference",
            str(task / "tests" / "reference.json"),
            "--judge",
            str(task / "tests" / "judge.json"),
            "--code-dir",
            str(task / "tests" / "code4eval"),
            "--response",
            str(response),
            "--log-dir",
            str(log_dir),
            "--api-key",
            "mock",
            "--base-url",
            base_url,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    record_file = log_dir / "agentif_result.json"
    return {
        "exit": proc.returncode,
        "reward": json.loads((log_dir / "reward.json").read_text())
        if (log_dir / "reward.json").exists()
        else None,
        "record": json.loads(record_file.read_text(encoding="utf-8")) if record_file.exists() else None,
        "stderr": proc.stderr[-2000:],
    }


def condition_only_unparsed(constraint) -> bool:
    """Upstream's "judge_unparsed" on a lone llm_conditional_check comes from the data, not the judge."""
    return constraint.get("null_reason") == "judge_unparsed" and [
        s["type"] for s in constraint["evaluation"]
    ] == ["llm_conditional_check"]


def outcome(constraints):
    return [(c.get("id"), c.get("score"), c.get("null_reason")) for c in constraints]


def harbor_all(tasks_dir, records, indices, base_url, work):
    with ThreadPoolExecutor(max_workers=8) as pool:
        runs = list(pool.map(lambda i: run_harbor_verifier(tasks_dir, records, i, base_url, work), indices))
    return dict(zip(indices, runs, strict=True))


@pytest.mark.slow
def test_full_benchmark_equivalence_with_yesno_judge(tasks_dir, records, eval_json, tmp_path):
    indices = list(range(len(records)))
    with MockOpenAI("yesno") as judge:
        upstream = run_upstream(records, indices, eval_json, judge.base_url, tmp_path / "upstream")
        harbor = harbor_all(tasks_dir, records, indices, judge.base_url, tmp_path / "harbor")

    mismatches = []
    for i in indices:
        run = harbor[i]
        assert run["exit"] == 0, (i, run["stderr"])
        if outcome(run["record"]["result"]["constraints"]) != outcome(upstream["by_index"][i]["constraints"]):
            mismatches.append(i)
    assert mismatches == []

    # Pooled official metrics: upstream compute_accuracy over Harbor's per-task results must equal
    # upstream's own accuracy.json for the same frozen predictions.
    evaluation = load_evaluation_module()
    pooled = evaluation.compute_accuracy([harbor[i]["record"]["result"] for i in indices])
    for key in ("CSR", "ISR", "by_constraint_presentation_type", "by_constraint_type", "meta_constraints"):
        assert pooled[key] == upstream["accuracy"][key], key

    # Reconcile every constraint: scored + each exclusion reason must add up to the total.
    total = sum(len(r["constraints"]) for r in records)
    reasons: dict[str, int] = {}
    code_errors = []
    for i in indices:
        for c in harbor[i]["record"]["result"]["constraints"]:
            if c.get("score") is None:
                reason = c.get("null_reason")
                if condition_only_unparsed(c):
                    reason = "judge_unparsed (condition-only constraint, data-driven)"
                reasons[reason] = reasons.get(reason, 0) + 1
                if reason == "code_error":
                    code_errors.append(f"{task_id_for(i)}#{c['id']}")
    scored = pooled["CSR"]["total"]
    assert scored + sum(reasons.values()) == total
    failure = upstream["accuracy"]["failure_stats"]
    assert reasons.get("condition_not_met", 0) == failure["other_excluded"]["condition_not_met"]
    assert reasons.get("code_error", 0) == failure["other_excluded"]["code_error"]

    summary = {
        "tasks": len(indices),
        "constraints": total,
        "upstream_CSR": upstream["accuracy"]["CSR"],
        "upstream_ISR": upstream["accuracy"]["ISR"],
        "harbor_CSR": pooled["CSR"],
        "harbor_ISR": pooled["ISR"],
        "per_constraint_mismatches": len(mismatches),
        "judge_requests": len(judge.requests),
        "reconciliation": {
            "note": "Counts for these frozen replies and the mocked YES/NO judge; exclusions depend on the "
            "reply and the judge's condition answers, so they differ for real runs.",
            "total_constraints": total,
            "scored": scored,
            "excluded_by_reason": dict(sorted(reasons.items())),
            "code_error_constraints": code_errors,
            "upstream_failure_stats": failure,
        },
    }
    out = Path(__file__).resolve().parent / "evidence" / "verifier_equivalence_yesno.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(summary, indent=2) + "\n")


def test_judge_failures_become_evaluation_errors(tasks_dir, records, eval_json, tmp_path):
    # Instructions with LLM-judged constraints, spread over the file.
    indices = [
        i
        for i, r in enumerate(records)
        if any(s["type"].startswith("llm") for c in r["constraints"] for s in c["evaluation"])
    ][::9]
    with MockOpenAI("faulty") as judge:
        upstream = run_upstream(records, indices, eval_json, judge.base_url, tmp_path / "upstream")
        harbor = harbor_all(tasks_dir, records, indices, judge.base_url, tmp_path / "harbor")

    judge_failure = {"judge_null", "judge_unparsed", "not_evaluated"}
    n_error = n_scored = 0
    for i in indices:
        up = upstream["by_index"][i]
        run = harbor[i]
        if any(
            c.get("null_reason") in judge_failure and not condition_only_unparsed(c)
            for c in up["constraints"]
        ):
            n_error += 1
            assert run["exit"] == 3 and run["reward"] is None, i
            assert run["record"]["status"] == "judge_error"
        else:
            n_scored += 1
            assert run["exit"] == 0, (i, run["stderr"])
            assert outcome(run["record"]["result"]["constraints"]) == outcome(up["constraints"]), i
    assert n_error > 0 and n_scored > 0  # both paths exercised


def test_judge_unavailable_is_an_error(tasks_dir, records, tmp_path, monkeypatch):
    index = next(
        i
        for i, r in enumerate(records)
        if any(s["type"] == "llm" for c in r["constraints"] for s in c["evaluation"])
    )
    task = tasks_dir / task_id_for(index)
    response = tmp_path / "response.txt"
    response.write_text("some reply", encoding="utf-8")
    monkeypatch.setattr("time.sleep", lambda s: None)  # upstream backs off 3s, 6s, ... between retries
    sys.path.insert(0, str(task / "tests"))
    import importlib

    verify = importlib.import_module("agentif_verify")
    with MockOpenAI("down") as judge:
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "agentif_verify.py",
                "--reference",
                str(task / "tests" / "reference.json"),
                "--judge",
                str(task / "tests" / "judge.json"),
                "--code-dir",
                str(task / "tests" / "code4eval"),
                "--response",
                str(response),
                "--log-dir",
                str(tmp_path / "logs"),
                "--api-key",
                "mock",
                "--base-url",
                judge.base_url,
            ],
        )
        assert verify.main() == 3
        # upstream makes 10 attempts (each with the OpenAI SDK's own retries), then gives up
        assert len(judge.requests) >= 10
    assert not (tmp_path / "logs" / "reward.json").exists()
    record = json.loads((tmp_path / "logs" / "agentif_result.json").read_text())
    assert record["status"] == "judge_unavailable"
