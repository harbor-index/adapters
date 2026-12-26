"""Score parity runs on exactly the frozen 22-task P-Hard subset.

Upstream's evaluation/evaluate.py scores every answer key under its task
directory and needs both splits present: run on 22 tasks against the full
directory, 22/22 correct reads as 22/222; given only the 22 tasks, the empty
Easy split divides by zero. This script applies the same Raw/Strict
definitions (via this adapter's verifier) to the same frozen ID list
(src/p_bench/parity_task_ids.txt) on both sides, with denominator 22.

A rollout that finished without a usable answer scores 0. A rollout that did
not finish (API, container, timeout or verifier error, or no result at all) is
not a score: the script lists it and exits 1 without reporting anything, so it
can be rerun first. That matches upstream's runner, which exits before scoring
and resumes unfinished tasks. To rerun only those tasks:

  original  repeat the same run_benchmark.py command (finished tasks are skipped)
  harbor    harbor job resume -p JOB_DIR -f <error type listed below>

  uv run python score_parity_subset.py original RUN_DIR [RUN_DIR ...]
      RUN_DIR: a Fisher-R1 run_benchmark.py --output-dir (<task_id>/result.json)
  uv run python score_parity_subset.py harbor JOB_DIR [JOB_DIR ...]
      JOB_DIR: a Harbor job directory (trials of the parity tasks)

Prints JSON: per-run Raw/Strict rates (fractions), their mean and sample SEM,
and per-task outcomes for paired diagnostics.
"""

import argparse
import importlib.util
import json
import math
import statistics
from pathlib import Path

from p_bench.adapter import BENCHMARK, ORG, TEMPLATE_DIR, PBenchAdapter, load_parity_task_ids, sanitize


def load_grader():
    spec = importlib.util.spec_from_file_location(
        "grade_pbench", TEMPLATE_DIR / "tests" / "grade_pbench.py"
    )
    grader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(grader)
    return grader


def score_original(run_dir: Path, gold: dict, grader) -> tuple[dict, dict]:
    """({task_id: (raw, strict)}, {task_id: why it has no score})."""
    outcomes, incomplete = {}, {}
    for task_id, key in gold.items():
        try:
            predicted = json.loads((run_dir / task_id / "result.json").read_text())["predicted"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            incomplete[task_id] = f"no usable result.json ({type(exc).__name__})"
            continue
        conclusion = str(predicted.get("conclusion") or "").lower()
        decision = (
            "fail_to_reject" if "fail to reject" in conclusion
            else "reject" if "reject" in conclusion
            else None
        )
        raw = decision == key["decision"]
        strict = False
        if raw and predicted.get("p_value") is not None:
            try:
                pred_z = grader.two_sided_z(grader.parse_p_value(predicted["p_value"]))
                gold_z = grader.two_sided_z(key["p_value"])
                strict = abs(pred_z - gold_z) < grader.STRICT_THRESHOLD
            except grader.InvalidSubmission:
                pass
        outcomes[task_id] = (raw, strict)
    return outcomes, incomplete


def score_harbor(job_dir: Path, gold: dict) -> tuple[dict, dict]:
    """({task_id: (raw, strict)}, {task_id: why it has no score})."""
    by_name = {f"{ORG}/{BENCHMARK}__{sanitize(t)}": t for t in gold}
    outcomes = {}
    incomplete = {task_id: "no trial result" for task_id in gold}
    seen = set()
    for result_path in sorted(job_dir.glob("*/result.json")):
        result = json.loads(result_path.read_text())
        task_id = by_name.get(result.get("task_name"))
        if task_id is None:
            continue  # a task outside the parity subset
        if task_id in seen:
            raise ValueError(f"{job_dir}: more than one trial for {task_id}")
        seen.add(task_id)
        exception = result.get("exception_info")
        if exception:
            incomplete[task_id] = str(exception.get("exception_type") or "unknown error")
            continue
        try:
            metrics = json.loads((result_path.parent / "verifier" / "metrics.json").read_text())
            outcomes[task_id] = (bool(metrics["raw"]), bool(metrics["strict"]))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            incomplete[task_id] = f"no usable verifier/metrics.json ({type(exc).__name__})"
            continue
        del incomplete[task_id]
    return outcomes, incomplete


def summarize(values: list[float]) -> dict:
    sem = statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else None
    return {"mean": statistics.mean(values), "sem": sem, "per_run": values}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("side", choices=["original", "harbor"])
    parser.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args()

    ids = load_parity_task_ids()
    manifest = PBenchAdapter(output_dir=Path("."))._load_manifest()
    rows = manifest.set_index("task_id").loc[ids]
    gold = {
        task_id: {"decision": row.decision, "p_value": float(row.p_value)}
        for task_id, row in rows.iterrows()
    }
    grader = load_grader()

    per_run, unfinished = {}, []
    for run in args.runs:
        if args.side == "original":
            outcomes, incomplete = score_original(run, gold, grader)
        else:
            outcomes, incomplete = score_harbor(run, gold)
        per_run[str(run)] = outcomes
        unfinished += [f"  {run}: {task}: {why}" for task, why in sorted(incomplete.items())]
    if unfinished:
        raise SystemExit(
            f"{len(unfinished)} rollout(s) did not finish; rerun them before scoring:\n"
            + "\n".join(unfinished)
        )

    n = len(ids)
    report = {
        "side": args.side,
        "n_tasks": n,
        "raw": summarize([sum(o[0] for o in r.values()) / n for r in per_run.values()]),
        "strict": summarize([sum(o[1] for o in r.values()) / n for r in per_run.values()]),
        "per_task": {
            run: {t: {"raw": o[0], "strict": o[1]} for t, o in r.items()}
            for run, r in per_run.items()
        },
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
