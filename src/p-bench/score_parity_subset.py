"""Score parity runs on exactly the frozen 22-task P-Hard subset.

Upstream's evaluation/evaluate.py scores every answer key under its task
directory and needs both splits present: run on 22 tasks against the full
directory, 22/22 correct reads as 22/222; given only the 22 tasks, the empty
Easy split divides by zero. This script applies the same Raw/Strict
definitions (via this adapter's verifier) to the same frozen ID list
(src/p_bench/parity_task_ids.txt) on both sides, with denominator 22 and any
missing or unparseable result counted as a failure, as upstream does.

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


def score_original(run_dir: Path, gold: dict, grader) -> dict:
    outcomes = {}
    for task_id, key in gold.items():
        try:
            predicted = json.loads((run_dir / task_id / "result.json").read_text())
            predicted = predicted.get("predicted") or {}
        except (OSError, ValueError, AttributeError):
            predicted = {}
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
    return outcomes


def score_harbor(job_dir: Path, gold: dict) -> dict:
    by_name = {f"{ORG}/{BENCHMARK}__{sanitize(t)}": t for t in gold}
    outcomes = {task_id: (False, False) for task_id in gold}
    seen = set()
    for result_path in sorted(job_dir.glob("*/result.json")):
        task_id = by_name.get(json.loads(result_path.read_text()).get("task_name"))
        if task_id is None:
            continue  # a task outside the parity subset
        if task_id in seen:
            raise ValueError(f"{job_dir}: more than one trial for {task_id}")
        seen.add(task_id)
        metrics_path = result_path.parent / "verifier" / "metrics.json"
        if metrics_path.is_file():
            metrics = json.loads(metrics_path.read_text())
            outcomes[task_id] = (bool(metrics.get("raw")), bool(metrics.get("strict")))
    return outcomes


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

    per_run = {}
    for run in args.runs:
        if args.side == "original":
            per_run[str(run)] = score_original(run, gold, grader)
        else:
            per_run[str(run)] = score_harbor(run, gold)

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
