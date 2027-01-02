"""Symmetric Original-vs-Harbor parity runner for EnvSimBench.

Follows the required symmetric ramp-up order from docs/adapters.mdx:
  1. --mode sanity  : 10-task stratified sanity check (1 run Original + 1 run Harbor)
  2. --mode round --round-idx 1 : full 40-task Round 1 (Original + Harbor)
  3. --mode round --round-idx 2 : full 40-task Round 2 (Original + Harbor)
  4. --mode round --round-idx 3 : full 40-task Round 3 (Original + Harbor)
  5. --mode summarize : recompute mean +/- sample SEM from per-task results,
                        verify round/model/task-population/exception integrity,
                        compute unmodified upstream baseline scores, and emit
                        sanitized summary JSON.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ADAPTER_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ADAPTER_DIR.parents[1]
SRC_DIR = ADAPTER_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from envsimbench.adapter import EnvsimbenchAdapter
from envsimbench.grading import grade_prediction, grade_prediction_upstream_unmodified
from envsimbench.parity_client import (
    build_upstream_messages,
    call_single_completion,
)

# OpenAI published rates for gpt-5.4-mini-2026-03-17 (USD per 1M tokens)
MODEL_RATES_PER_M: dict[str, tuple[float, float, float]] = {
    "gpt-5.4-mini-2026-03-17": (0.75, 0.075, 4.50),  # (uncached_in, cached_in, out)
    "gpt-4.1-mini-2025-04-14": (0.40, 0.10, 1.60),
    "gpt-5.4-nano-2026-03-17": (0.20, 0.02, 1.25),
}

_TRIAL_RE = re.compile(r"^result_(original|harbor)_trial(\d+)\.json$")


def load_dotenv(env_path: Path) -> None:
    """Load simple KEY=VALUE lines from .env, stripping matching surrounding quotes."""
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        val = v.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        os.environ.setdefault(k.strip(), val)


def _resolve_optional_float(cli_val: float | None, env_key: str) -> float | None:
    if cli_val is not None:
        return float(cli_val)
    raw = os.environ.get(env_key)
    return float(raw) if raw else None


def _dataset_has_all_tasks(dataset_dir: Path, expected_ids: list[str]) -> bool:
    """Verify every expected task directory and required template files exist."""
    if not dataset_dir.is_dir():
        return False
    for tid in expected_ids:
        tdir = dataset_dir / tid
        if not (
            (tdir / "task.toml").is_file()
            and (tdir / "instruction.md").is_file()
            and (tdir / "tests" / "expected.json").is_file()
        ):
            return False
    return True


def select_sanity_records(parity_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pick 10 tasks: exactly 1 from each of EnvSimBench's 10 official categories."""
    seen: set[str] = set()
    chosen: list[dict[str, Any]] = []
    for rec in parity_records:
        cat = rec["category"]
        if cat not in seen:
            seen.add(cat)
            chosen.append(rec)
    return sorted(chosen, key=lambda r: r["task_id"])


def run_original_arm(
    records: list[dict[str, Any]],
    *,
    model: str,
    reasoning_effort: str | None,
    temperature: float | None,
    max_completion_tokens: int,
    timeout_sec: float,
    workers: int,
    out_file: Path,
) -> dict[str, Any]:
    """Run Original arm using exact upstream 10.eval_model.py prompts + symmetric grader."""
    results: list[dict[str, Any]] = []

    def _eval_one(rec: dict[str, Any]) -> dict[str, Any]:
        cfg_before_str = json.dumps(rec["config_before"], ensure_ascii=False, indent=2)
        messages = build_upstream_messages(
            env_code=rec["env_code"],
            config_before_json=cfg_before_str,
            call_str=rec["call_str"],
        )
        comp = call_single_completion(
            messages=messages,
            model=model,
            reasoning_effort=reasoning_effort,
            temperature=temperature,
            max_completion_tokens=max_completion_tokens,
            timeout_sec=timeout_sec,
        )
        graded = grade_prediction(
            comp["content"],
            rec["config_before"],
            rec["config_after"],
            rec["observation"],
        )
        return {
            "task_id": rec["task_id"],
            "category": rec["category"],
            "requested_model": comp["requested_model"],
            "returned_model": comp["returned_model"],
            "finish_reason": comp["finish_reason"],
            "prompt_sha256": comp["prompt_sha256"],
            "request_sha256": comp["request_sha256"],
            "prompt_tokens": comp["prompt_tokens"],
            "cached_tokens": comp["cached_tokens"],
            "completion_tokens": comp["completion_tokens"],
            "reasoning_tokens": comp["reasoning_tokens"],
            "elapsed_sec": comp["elapsed_sec"],
            "content": comp["content"],
            **graded,
        }

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_eval_one, r) for r in records]
        for fut in as_completed(futs):
            results.append(fut.result())

    results.sort(key=lambda x: x["task_id"])
    n = len(results)
    cm_pct = 100.0 * sum(r["config_match"] for r in results) / n
    fm_pct = 100.0 * sum(r["feedback_match"] for r in results) / n
    jm_pct = 100.0 * sum(r["joint_match"] for r in results) / n

    payload = {
        "arm": "original",
        "model": model,
        "effective_settings": {
            "model": model,
            "reasoning_effort": reasoning_effort,
            "temperature": temperature,
            "max_completion_tokens": max_completion_tokens,
            "timeout_sec": timeout_sec,
        },
        "n_tasks": n,
        "config_match_pct": round(cm_pct, 4),
        "feedback_match_pct": round(fm_pct, 4),
        "joint_match_pct": round(jm_pct, 4),
        "prompt_tokens": sum(r["prompt_tokens"] for r in results),
        "cached_tokens": sum(r["cached_tokens"] for r in results),
        "completion_tokens": sum(r["completion_tokens"] for r in results),
        "reasoning_tokens": sum(r["reasoning_tokens"] for r in results),
        "results": results,
    }
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"[ORIGINAL] n={n} CM={cm_pct:.2f}% FM={fm_pct:.2f}% Joint={jm_pct:.2f}% "
        f"(in={payload['prompt_tokens']}, cached={payload['cached_tokens']}, "
        f"out={payload['completion_tokens']})"
    )
    return payload


def run_harbor_arm(
    dataset_dir: Path,
    records: list[dict[str, Any]],
    *,
    model: str,
    reasoning_effort: str | None,
    temperature: float | None,
    max_completion_tokens: int,
    timeout_sec: float,
    n_concurrent: int,
    jobs_dir: Path,
    job_name: str,
    out_file: Path,
) -> dict[str, Any]:
    """Run Harbor arm via real `harbor run` with separate verifier Docker containers."""
    env = dict(os.environ)
    local_bin = str(Path.home() / ".local" / "bin")
    env["PATH"] = f"{local_bin}{os.pathsep}{env.get('PATH', '')}"
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{SRC_DIR}{os.pathsep}{existing_pp}" if existing_pp else str(SRC_DIR)
    )
    if reasoning_effort:
        env["ENVSIMBENCH_REASONING_EFFORT"] = reasoning_effort
    else:
        env.pop("ENVSIMBENCH_REASONING_EFFORT", None)
    if temperature is not None:
        env["ENVSIMBENCH_TEMPERATURE"] = str(temperature)
    else:
        env.pop("ENVSIMBENCH_TEMPERATURE", None)
    env["ENVSIMBENCH_MAX_COMPLETION_TOKENS"] = str(max_completion_tokens)
    env["ENVSIMBENCH_TIMEOUT_SEC"] = str(timeout_sec)

    harbor_bin = shutil.which("harbor", path=env["PATH"]) or "harbor"
    cmd = [
        harbor_bin,
        "run",
        "-p",
        str(dataset_dir),
        "--agent",
        "envsimbench.parity_agent:EnvsimbenchSingleCallAgent",
        "-m",
        f"openai/{model}",
        "-n",
        str(n_concurrent),
        "--max-retries",
        "3",
        "--jobs-dir",
        str(jobs_dir),
        "--job-name",
        job_name,
    ]
    if reasoning_effort:
        cmd.extend(["--ak", f"reasoning_effort={reasoning_effort}"])
    if temperature is not None:
        cmd.extend(["--ak", f"temperature={temperature}"])
    cmd.extend(["--ak", f"max_completion_tokens={max_completion_tokens}"])
    cmd.extend(["--ak", f"timeout_sec={timeout_sec}"])

    print("[HARBOR] Running:", " ".join(cmd))
    proc = subprocess.run(cmd, env=env, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"harbor run failed with exit code {proc.returncode}")

    return collect_harbor_job(
        job_run=jobs_dir / job_name,
        records=records,
        model=model,
        reasoning_effort=reasoning_effort,
        temperature=temperature,
        max_completion_tokens=max_completion_tokens,
        timeout_sec=timeout_sec,
        out_file=out_file,
    )


def _resolve_job_run_dir(jobs_dir: Path, job_name: str | None) -> Path:
    if job_name:
        target = jobs_dir / job_name
        if not (target / "result.json").is_file():
            raise RuntimeError(f"Expected completed Harbor job at {target}")
        return target
    job_runs = sorted(
        p for p in jobs_dir.iterdir() if p.is_dir() and (p / "result.json").is_file()
    )
    if len(job_runs) != 1:
        raise RuntimeError(
            f"Expected exactly 1 completed Harbor job under {jobs_dir} when "
            f"--job-name is omitted, found {len(job_runs)}"
        )
    return job_runs[0]


def collect_harbor_job(
    *,
    job_run: Path,
    records: list[dict[str, Any]],
    model: str,
    reasoning_effort: str | None,
    temperature: float | None,
    max_completion_tokens: int,
    timeout_sec: float,
    out_file: Path,
) -> dict[str, Any]:
    """Collect, validate, and sanitize a completed Harbor parity job directory."""
    if not (job_run / "result.json").is_file():
        raise RuntimeError(f"Missing job result.json in {job_run}")

    rec_by_id = {r["task_id"]: r for r in records}
    expected_ids = set(rec_by_id)
    results: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    cross_agreements = 0
    exceptions_found: list[str] = []

    trial_dirs = sorted(p for p in job_run.iterdir() if p.is_dir() and "__" in p.name)
    for trial_dir in trial_dirs:
        task_id = trial_dir.name.split("__", 1)[0]
        if task_id not in rec_by_id:
            raise RuntimeError(f"Unexpected task_id {task_id!r} in {trial_dir.name}")
        if task_id in seen_ids:
            raise RuntimeError(
                f"Duplicate trial for task_id {task_id!r} in {job_run.name}"
            )
        seen_ids.add(task_id)

        trial_result_path = trial_dir / "result.json"
        if not trial_result_path.is_file():
            raise RuntimeError(f"Missing trial result.json for {task_id}")
        trial_result = json.loads(trial_result_path.read_text(encoding="utf-8"))
        if trial_result.get("exception_info") is not None:
            exceptions_found.append(f"{task_id}: {trial_result['exception_info']}")
            continue

        reward_path = trial_dir / "verifier" / "reward.json"
        trace_path = trial_dir / "agent" / "parity_trace.json"
        if not reward_path.is_file():
            raise RuntimeError(f"Missing verifier/reward.json for {task_id}")
        if not trace_path.is_file():
            raise RuntimeError(f"Missing agent/parity_trace.json for {task_id}")

        rec = rec_by_id[task_id]
        rewards = json.loads(reward_path.read_text(encoding="utf-8"))
        trace = json.loads(trace_path.read_text(encoding="utf-8"))

        if trace.get("requested_model") != model:
            raise RuntimeError(
                f"Model mismatch for {task_id}: expected {model!r}, "
                f"got {trace.get('requested_model')!r}"
            )

        # Independent local cross-grade check of Harbor's raw completion
        local_g = grade_prediction(
            trace["content"],
            rec["config_before"],
            rec["config_after"],
            rec["observation"],
        )
        agree = (
            local_g["config_match"] == rewards["config_match"]
            and local_g["feedback_match"] == rewards["feedback_match"]
            and local_g["joint_match"] == rewards["joint_match"]
        )
        if not agree:
            raise RuntimeError(
                f"Cross-scorer disagreement on {task_id}: "
                f"local={local_g} vs harbor={rewards}"
            )
        cross_agreements += 1

        results.append(
            {
                "task_id": task_id,
                "trial_name": trial_dir.name,
                "category": rec["category"],
                "requested_model": trace["requested_model"],
                "returned_model": trace["returned_model"],
                "finish_reason": trace["finish_reason"],
                "prompt_sha256": trace["prompt_sha256"],
                "request_sha256": trace.get("request_sha256"),
                "prompt_tokens": trace["prompt_tokens"],
                "cached_tokens": trace["cached_tokens"],
                "completion_tokens": trace["completion_tokens"],
                "reasoning_tokens": trace["reasoning_tokens"],
                "elapsed_sec": trace["elapsed_sec"],
                "content": trace["content"],
                "config_match": rewards["config_match"],
                "feedback_match": rewards["feedback_match"],
                "joint_match": rewards["joint_match"],
                "reward": rewards["reward"],
                "cross_scorer_agree": agree,
            }
        )

    if exceptions_found:
        raise RuntimeError(
            f"Found {len(exceptions_found)} Harbor trial exceptions: "
            + "; ".join(exceptions_found[:5])
        )
    if seen_ids != expected_ids:
        missing = sorted(expected_ids - seen_ids)
        raise RuntimeError(
            f"Incomplete Harbor trial coverage in {job_run.name}: "
            f"missing {len(missing)} tasks ({missing[:5]})"
        )

    results.sort(key=lambda x: x["task_id"])
    n = len(results)
    cm_pct = 100.0 * sum(r["config_match"] for r in results) / n
    fm_pct = 100.0 * sum(r["feedback_match"] for r in results) / n
    jm_pct = 100.0 * sum(r["joint_match"] for r in results) / n

    # Store only the sanitized job directory basename (never absolute host paths).
    payload = {
        "arm": "harbor",
        "job_name": job_run.name,
        "model": model,
        "effective_settings": {
            "model": model,
            "reasoning_effort": reasoning_effort,
            "temperature": temperature,
            "max_completion_tokens": max_completion_tokens,
            "timeout_sec": timeout_sec,
        },
        "n_tasks": n,
        "n_exceptions": 0,
        "cross_scorer_agreement": f"{cross_agreements}/{n}",
        "config_match_pct": round(cm_pct, 4),
        "feedback_match_pct": round(fm_pct, 4),
        "joint_match_pct": round(jm_pct, 4),
        "prompt_tokens": sum(r["prompt_tokens"] for r in results),
        "cached_tokens": sum(r["cached_tokens"] for r in results),
        "completion_tokens": sum(r["completion_tokens"] for r in results),
        "reasoning_tokens": sum(r["reasoning_tokens"] for r in results),
        "results": results,
    }
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"[HARBOR]   n={n} CM={cm_pct:.2f}% FM={fm_pct:.2f}% Joint={jm_pct:.2f}% "
        f"cross_agree={cross_agreements}/{n} "
        f"(in={payload['prompt_tokens']}, cached={payload['cached_tokens']}, "
        f"out={payload['completion_tokens']})"
    )
    return payload


def verify_prompt_identity(
    orig: dict[str, Any], harb: dict[str, Any]
) -> tuple[int, int]:
    o_map = {r["task_id"]: r["prompt_sha256"] for r in orig["results"]}
    h_map = {r["task_id"]: r["prompt_sha256"] for r in harb["results"]}
    if set(o_map) != set(h_map):
        raise RuntimeError("Original and Harbor result sets have differing task IDs")
    matched = sum(1 for tid, h in o_map.items() if h_map.get(tid) == h)
    return matched, len(o_map)


def mean_sem(vals: list[float]) -> tuple[float, float]:
    """Compute (mean, sample SEM) per docs/adapters.mdx; undefined for n < 2."""
    n = len(vals)
    if n < 2:
        raise ValueError(f"sample SEM requires n >= 2 runs, got n={n}")
    m = sum(vals) / n
    var = sum((x - m) ** 2 for x in vals) / (n * (n - 1))
    return m, math.sqrt(var)


def ranges_overlap(a: list[float], b: list[float]) -> bool:
    return max(a) >= min(b) and max(b) >= min(a)


def estimate_cost_usd(
    model: str, prompt_tokens: int, cached_tokens: int, completion_tokens: int
) -> float:
    r_in, r_cached, r_out = MODEL_RATES_PER_M.get(model, (0.75, 0.075, 4.50))
    uncached = max(0, prompt_tokens - cached_tokens)
    return (
        uncached * r_in + cached_tokens * r_cached + completion_tokens * r_out
    ) / 1_000_000.0


def _load_matched_rounds(
    rc_dir: Path, expected_ids: set[str], expected_model: str
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load Original and Harbor result files matched explicitly by round index."""
    by_arm: dict[str, dict[int, Path]] = {"original": {}, "harbor": {}}
    for p in sorted(rc_dir.iterdir()):
        if not p.is_file():
            continue
        m = _TRIAL_RE.match(p.name)
        if m:
            by_arm[m.group(1)][int(m.group(2))] = p

    orig_rounds = sorted(by_arm["original"])
    harb_rounds = sorted(by_arm["harbor"])
    if orig_rounds != harb_rounds:
        raise RuntimeError(
            f"Mismatched round indices: original={orig_rounds} vs harbor={harb_rounds}"
        )
    if len(orig_rounds) < 2:
        raise RuntimeError(
            f"Need at least 2 matched parity rounds, found {len(orig_rounds)}"
        )

    origs: list[dict[str, Any]] = []
    harbs: list[dict[str, Any]] = []
    for ridx in orig_rounds:
        orig = json.loads(by_arm["original"][ridx].read_text(encoding="utf-8"))
        harb = json.loads(by_arm["harbor"][ridx].read_text(encoding="utf-8"))
        for arm_name, payload in (("original", orig), ("harbor", harb)):
            if payload.get("model") != expected_model:
                raise RuntimeError(
                    f"Round {ridx} {arm_name} model mismatch: "
                    f"expected {expected_model!r}, got {payload.get('model')!r}"
                )
            if arm_name == "harbor" and payload.get("n_exceptions", 0) != 0:
                raise RuntimeError(
                    f"Round {ridx} harbor reported {payload.get('n_exceptions')} exceptions"
                )
            tids = [r["task_id"] for r in payload["results"]]
            if len(tids) != len(set(tids)) or set(tids) != expected_ids:
                raise RuntimeError(
                    f"Round {ridx} {arm_name} task population does not match expected split"
                )
            for row in payload["results"]:
                if row.get("returned_model") != expected_model:
                    raise RuntimeError(
                        f"Round {ridx} {arm_name} task {row['task_id']} returned_model mismatch: "
                        f"expected {expected_model!r}, got {row.get('returned_model')!r}"
                    )
        origs.append(orig)
        harbs.append(harb)
    return origs, harbs


def _recompute_round_pcts(
    payload: dict[str, Any], rec_by_id: dict[str, dict[str, Any]], *, upstream: bool
) -> tuple[float, float, float]:
    """Recompute CM/FM/JM percentages directly from per-task completions."""
    n = len(payload["results"])
    cm = fm = jm = 0.0
    for row in payload["results"]:
        rec = rec_by_id[row["task_id"]]
        if upstream:
            g = grade_prediction_upstream_unmodified(
                row["content"],
                rec["config_before"],
                rec["config_after"],
                rec["observation"],
            )
        else:
            g = grade_prediction(
                row["content"],
                rec["config_before"],
                rec["config_after"],
                rec["observation"],
            )
        cm += g["config_match"]
        fm += g["feedback_match"]
        jm += g["joint_match"]
    return round(100.0 * cm / n, 4), round(100.0 * fm / n, 4), round(100.0 * jm / n, 4)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=("sanity", "round", "collect-harbor", "summarize"),
        required=True,
    )
    parser.add_argument("--round-idx", type=int, default=1)
    parser.add_argument("--job-name", default=None)
    parser.add_argument("--model", default="gpt-5.4-mini-2026-03-17")
    parser.add_argument("--reasoning-effort", default="low")
    parser.add_argument("--temperature", type=float, default=None)
    parser.add_argument("--max-completion-tokens", type=int, default=16384)
    parser.add_argument("--timeout-sec", type=float, default=None)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--n-concurrent", type=int, default=8)
    parser.add_argument("--data-file", type=Path, default=None)
    parser.add_argument(
        "--out-root",
        type=Path,
        default=REPO_ROOT / "jobs" / "envsimbench-parity-runs",
    )
    args = parser.parse_args()

    load_dotenv(REPO_ROOT / ".env")
    temperature = _resolve_optional_float(args.temperature, "ENVSIMBENCH_TEMPERATURE")
    timeout_sec = (
        _resolve_optional_float(args.timeout_sec, "ENVSIMBENCH_TIMEOUT_SEC") or 90.0
    )

    adapter = EnvsimbenchAdapter(
        output_dir=REPO_ROOT / "datasets" / "envsimbench-parity",
        data_file=args.data_file,
        split="parity",
    )
    parity_records = adapter._resolve_target_records()
    rec_by_id = {r["task_id"]: r for r in parity_records}

    if args.mode == "sanity":
        sanity_records = select_sanity_records(parity_records)
        sanity_ids = [r["task_id"] for r in sanity_records]
        sanity_ds = REPO_ROOT / "datasets" / "envsimbench-sanity"
        EnvsimbenchAdapter(
            output_dir=sanity_ds,
            data_file=args.data_file,
            split="parity",
            task_ids=sanity_ids,
            overwrite=True,
        ).run()

        orig = run_original_arm(
            sanity_records,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            temperature=temperature,
            max_completion_tokens=args.max_completion_tokens,
            timeout_sec=timeout_sec,
            workers=args.workers,
            out_file=args.out_root / "sanity" / "original_sanity.json",
        )
        harb = run_harbor_arm(
            sanity_ds,
            sanity_records,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            temperature=temperature,
            max_completion_tokens=args.max_completion_tokens,
            timeout_sec=timeout_sec,
            n_concurrent=min(args.n_concurrent, len(sanity_records)),
            jobs_dir=args.out_root / "sanity" / "harbor_job",
            job_name=args.job_name or "sanity",
            out_file=args.out_root / "sanity" / "harbor_sanity.json",
        )
        m, tot = verify_prompt_identity(orig, harb)
        print(f"[SANITY CHECK] prompt_sha256 identity: {m}/{tot}")
        if m != tot:
            raise RuntimeError(f"Prompt SHA-256 mismatch: {m}/{tot}")
        return 0

    if args.mode == "round":
        ridx = args.round_idx
        parity_ds = REPO_ROOT / "datasets" / "envsimbench-parity"
        expected_ids = [r["task_id"] for r in parity_records]
        if not _dataset_has_all_tasks(parity_ds, expected_ids):
            EnvsimbenchAdapter(
                output_dir=parity_ds,
                data_file=args.data_file,
                split="parity",
                overwrite=True,
            ).run()

        orig = run_original_arm(
            parity_records,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            temperature=temperature,
            max_completion_tokens=args.max_completion_tokens,
            timeout_sec=timeout_sec,
            workers=args.workers,
            out_file=args.out_root
            / "results_collection"
            / f"result_original_trial{ridx}.json",
        )
        harb = run_harbor_arm(
            parity_ds,
            parity_records,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            temperature=temperature,
            max_completion_tokens=args.max_completion_tokens,
            timeout_sec=timeout_sec,
            n_concurrent=args.n_concurrent,
            jobs_dir=args.out_root / "harbor_parity" / f"round_{ridx}",
            job_name=args.job_name or f"round_{ridx}",
            out_file=args.out_root
            / "results_collection"
            / f"result_harbor_trial{ridx}.json",
        )
        m, tot = verify_prompt_identity(orig, harb)
        print(f"[ROUND {ridx}] prompt_sha256 identity: {m}/{tot}")
        if m != tot:
            raise RuntimeError(f"Round {ridx} prompt SHA-256 mismatch: {m}/{tot}")
        return 0

    if args.mode == "collect-harbor":
        ridx = args.round_idx
        job_run = _resolve_job_run_dir(
            args.out_root / "harbor_parity" / f"round_{ridx}", args.job_name
        )
        harb = collect_harbor_job(
            job_run=job_run,
            records=parity_records,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            temperature=temperature,
            max_completion_tokens=args.max_completion_tokens,
            timeout_sec=timeout_sec,
            out_file=args.out_root
            / "results_collection"
            / f"result_harbor_trial{ridx}.json",
        )
        orig_path = (
            args.out_root / "results_collection" / f"result_original_trial{ridx}.json"
        )
        if orig_path.is_file():
            orig = json.loads(orig_path.read_text(encoding="utf-8"))
            m, tot = verify_prompt_identity(orig, harb)
            print(f"[ROUND {ridx}] prompt_sha256 identity: {m}/{tot}")
            if m != tot:
                raise RuntimeError(f"Round {ridx} prompt SHA-256 mismatch: {m}/{tot}")
        return 0

    if args.mode == "summarize":
        rc_dir = args.out_root / "results_collection"
        origs, harbs = _load_matched_rounds(rc_dir, set(rec_by_id), args.model)

        o_corrected = [
            _recompute_round_pcts(x, rec_by_id, upstream=False) for x in origs
        ]
        h_corrected = [
            _recompute_round_pcts(x, rec_by_id, upstream=False) for x in harbs
        ]
        o_upstream = [_recompute_round_pcts(x, rec_by_id, upstream=True) for x in origs]
        h_upstream = [_recompute_round_pcts(x, rec_by_id, upstream=True) for x in harbs]

        def _metric_block(o_vals: list[float], h_vals: list[float]) -> dict[str, Any]:
            om, os_ = mean_sem(o_vals)
            hm, hs_ = mean_sem(h_vals)
            return {
                "original_runs": o_vals,
                "harbor_runs": h_vals,
                "original_mean_sem": f"{om:.2f} ± {os_:.2f}",
                "harbor_mean_sem": f"{hm:.2f} ± {hs_:.2f}",
                "ranges_overlap": ranges_overlap(o_vals, h_vals),
            }

        tot_in = sum(
            sum(r["prompt_tokens"] for r in x["results"]) for x in origs + harbs
        )
        tot_cached = sum(
            sum(r["cached_tokens"] for r in x["results"]) for x in origs + harbs
        )
        tot_out = sum(
            sum(r["completion_tokens"] for r in x["results"]) for x in origs + harbs
        )
        cost = estimate_cost_usd(args.model, tot_in, tot_cached, tot_out)

        prompt_matches = sum(
            verify_prompt_identity(o, h)[0] for o, h in zip(origs, harbs, strict=True)
        )
        prompt_total = sum(
            verify_prompt_identity(o, h)[1] for o, h in zip(origs, harbs, strict=True)
        )
        if prompt_matches != prompt_total:
            raise RuntimeError(
                f"Incomplete prompt_sha256 agreement across rounds: {prompt_matches}/{prompt_total}"
            )

        summary = {
            "model": args.model,
            "n_runs": len(origs),
            "n_tasks_per_run": len(parity_records),
            "prompt_sha256_identity": f"{prompt_matches}/{prompt_total}",
            "config_match": _metric_block(
                [t[0] for t in o_corrected], [t[0] for t in h_corrected]
            ),
            "feedback_match": _metric_block(
                [t[1] for t in o_corrected], [t[1] for t in h_corrected]
            ),
            "joint_match": _metric_block(
                [t[2] for t in o_corrected], [t[2] for t in h_corrected]
            ),
            "unmodified_upstream_baseline": {
                "config_match": _metric_block(
                    [t[0] for t in o_upstream], [t[0] for t in h_upstream]
                ),
                "feedback_match": _metric_block(
                    [t[1] for t in o_upstream], [t[1] for t in h_upstream]
                ),
                "joint_match": _metric_block(
                    [t[2] for t in o_upstream], [t[2] for t in h_upstream]
                ),
            },
            "tokens": {
                "prompt_tokens": tot_in,
                "cached_tokens": tot_cached,
                "completion_tokens": tot_out,
                "estimated_cost_usd": round(cost, 4),
            },
        }
        out_p = args.out_root / "parity_summary.json"
        out_p.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
