"""Aggregate TabArena-Lite parity from original and Harbor trials or published run files.

Mean reward is higher-is-better. For valid submissions it equals 1 minus mean
improvability / 100. Invalid submissions earn zero. Only the secondary
improvability statistic uses the historical RandomForest imputation.
Incomplete runs and infrastructure exceptions require investigation.

Reference errors come from the TabArena-v0.1 results at
https://tabarena.s3.amazonaws.com/cache/artifacts/tabarena-2025-06-12/methods/<Family>/results/model_results.parquet
(fold 0, *_c1_BAG_L1 defaults of CatBoost, Dummy, ExtraTrees, KNeighbors,
LightGBM, LinearModel, RandomForest and XGBoost). See arXiv:2506.16791, App. A.1.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src/tabarena"
REFERENCE = PACKAGE / "task-template/tests/tabarena_v01_fold0_defaults.csv"
SUBSET = PACKAGE / "data/parity_subset.json"


def load_reference(path):
    reference = {}
    with path.open() as stream:
        for row in csv.DictReader(stream):
            tid = int(row["task_id"])
            if tid in reference:
                raise ValueError(f"Duplicate reference for task {tid}")
            for key in ("best_default_error", "rf_default_error"):
                row[key] = float(row[key])
                if not math.isfinite(row[key]) or row[key] <= 0:
                    raise ValueError(f"Invalid {key} for task {tid}")
            reference[tid] = row
    return reference


def task_id_of(name):
    return int(name.removeprefix("tabarena/").split("-")[2])


def trials(path, side):
    """Yield task ID and native diagnostics, preserving Harbor's recorded reward."""
    if path.is_file():
        # The published compact run files preserve the original native errors.
        for row in json.loads(path.read_text()):
            yield task_id_of(row["task"]), row
    elif side == "original":
        for result in path.glob("*/native_result.json"):
            row = json.loads(result.read_text())
            yield int(row["task_id"]), row
    else:
        for result in path.glob("*/result.json"):
            trial = json.loads(result.read_text())
            if trial.get("exception_info"):
                raise ValueError(f"Trial exception in {result}")
            rewards = (trial.get("verifier_result") or {}).get("rewards")
            if not rewards:
                raise ValueError(f"Missing verifier reward in {result}")
            # Earlier verifiers stored native_error directly in reward.json.
            if "native_error" in rewards and "reward" not in rewards:
                details = rewards
            else:
                details = json.loads(
                    (result.parent / "verifier/result.json").read_text()
                )
                if rewards.get("reward") != details.get("reward"):
                    raise ValueError(f"Inconsistent reward in {result}")
            yield task_id_of(trial["task_name"]), details


def score_run(path, side, reference, task_ids):
    per_task = {}
    for tid, row in trials(path, side):
        if tid in per_task or tid not in task_ids:
            raise ValueError(f"Duplicate or unexpected task {tid} in {path}")
        ref = reference[tid]
        status = row.get("status", "scored")
        if row.get("exception") or status not in ("scored", "invalid_submission"):
            raise ValueError(f"Unscored trial for task {tid} in {path}")
        imputed = status == "invalid_submission"
        error = row.get("native_error")
        if not imputed and (
            type(error) not in (int, float) or not math.isfinite(error) or error < 0
        ):
            raise ValueError(f"Invalid native error for task {tid} in {path}")
        err = ref["rf_default_error"] if imputed else error
        best = min(ref["best_default_error"], err)
        reward = 0.0 if imputed else (1.0 if err == 0 else best / err)
        if "reward" in row and row["reward"] != reward:
            raise ValueError(f"Reward mismatch for task {tid} in {path}")
        per_task[tid] = {
            "native_error": None if imputed else error,
            "reward": reward,
            "imputed": imputed,
            "improvability": 0.0 if err == 0 else (err - best) / err * 100.0,
        }
    if len(per_task) != len(task_ids):
        raise ValueError(f"Incomplete run in {path}")
    return {
        "mean_reward": sum(per_task[t]["reward"] for t in task_ids) / len(task_ids),
        "mean_improvability": sum(per_task[t]["improvability"] for t in task_ids)
        / len(task_ids),
        "failures_imputed": sum(p["imputed"] for p in per_task.values()),
        "per_task": per_task,
    }


def mean_sem(values):
    n = len(values)
    mean = sum(values) / n
    sem = (
        math.sqrt(sum((v - mean) ** 2 for v in values) / (n * (n - 1)))
        if n > 1
        else float("nan")
    )
    return mean, sem


def summarize(values):
    return {
        "values": values,
        "mean_sem": "%.4f ± %.4f" % mean_sem(values) if len(values) > 1 else None,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--subset", type=Path, default=SUBSET)
    parser.add_argument("--harbor", type=Path, nargs="+", required=True)
    parser.add_argument("--native", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    reference = load_reference(args.reference)
    subset = json.loads(args.subset.read_text())
    task_ids = (
        [t["openml_task_id"] for t in subset["tasks"]]
        if "tasks" in subset
        else [task_id_of(name) for name in subset["task_names"]]
    )
    if not task_ids or len(set(task_ids)) != len(task_ids):
        parser.error("Expected a nonempty subset of distinct tasks")
    if len(args.native) != len(args.harbor):
        parser.error("Expected the same number of runs per side")
    summary = {
        "metric": "mean reference-relative reward (higher is better)",
        "n_tasks": len(task_ids),
        "runs": {},
        "per_task": {},
    }
    for side, paths in (("original", args.native), ("harbor", args.harbor)):
        if len({path.resolve() for path in paths}) != len(paths):
            parser.error(f"Duplicate {side} run path")
        runs = [score_run(p, side, reference, task_ids) for p in paths]
        summary["runs"][side] = {
            "run_dirs": [str(p) for p in paths],
            **summarize([r["mean_reward"] for r in runs]),
            "improvability_pct": summarize([r["mean_improvability"] for r in runs]),
            "failures_imputed": [r["failures_imputed"] for r in runs],
        }
        for tid in task_ids:
            ref = reference[tid]
            task = summary["per_task"].setdefault(
                ref["dataset"],
                {
                    "task_id": tid,
                    "problem_type": ref["problem_type"],
                    "metric": ref["metric"],
                    "best_default_error": ref["best_default_error"],
                },
            )
            task[f"{side}_errors"] = [r["per_task"][tid]["native_error"] for r in runs]
            task[f"{side}_rewards"] = [r["per_task"][tid]["reward"] for r in runs]
            task[f"{side}_imputed"] = [r["per_task"][tid]["imputed"] for r in runs]
    ov = summary["runs"]["original"]["values"]
    hv = summary["runs"]["harbor"]["values"]
    summary["ranges_overlap"] = max(ov) >= min(hv) and max(hv) >= min(ov)
    args.output.write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
    print(json.dumps({k: summary[k] for k in summary if k != "per_task"}, indent=2))


if __name__ == "__main__":
    main()
