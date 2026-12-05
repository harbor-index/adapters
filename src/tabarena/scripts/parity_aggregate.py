"""Aggregate TabArena parity runs (original/native vs Harbor) into one scalar per run.

Headline metric (TabArena paper, arXiv:2506.16791, appendix definition of "Improvability"):
    improvability_i = (err_i - best_i) / err_i * 100%,  averaged over datasets,
    best_i = min(best published TabArena-v0.1 default-config error on that fold, err_i)
Failed/invalid submissions are imputed with the published default RandomForest error,
the paper's imputation rule. Lower improvability is better.

Supporting (not gated): per-dataset native errors, per-problem-type mean native error
(binary 1-AUROC, multiclass log loss), failure counts.

Reference: scripts/tabarena_v01_fold0_defaults.csv, built from the published TabArena-v0.1
results (https://tabarena.s3.amazonaws.com/cache/artifacts/tabarena-2025-06-12/methods/<Family>/results/model_results.parquet;
fold 0, *_c1_BAG_L1 default configs of CatBoost, Dummy, ExtraTrees, KNeighbors, LightGBM,
LinearModel, RandomForest, XGBoost).

Usage (working directory src/tabarena):
  python scripts/parity_aggregate.py --reference scripts/tabarena_v01_fold0_defaults.csv \
      --subset src/tabarena/data/parity_subset.json \
      --harbor jobs/tabarena-parity-run1 jobs/tabarena-parity-run2 ... \
      --native <original-side run dirs> \
      --output parity_summary.json
Each --harbor arg is one Harbor job dir (= one run); each --native arg is one directory
holding <task_name>/native_result.json for one run.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path


def load_reference(path):
    with open(path) as stream:
        return {
            int(r["task_id"]): {
                **r,
                "best_default_error": float(r["best_default_error"]),
                "rf_default_error": float(r["rf_default_error"]),
            }
            for r in csv.DictReader(stream)
        }


def task_id_of(name):
    return int(name.removeprefix("tabarena/").split("-")[2])


def harbor_run(job_dir):
    errors = {}
    for result in Path(job_dir).glob("*/result.json"):
        d = json.loads(result.read_text())
        rewards = (d.get("verifier_result") or {}).get("rewards") or {}
        tid = task_id_of(d["task_name"])
        if tid in errors:
            raise ValueError(f"Duplicate trial for task {tid} in {job_dir}")
        value = rewards.get("native_error")
        errors[tid] = {
            "native_error": value
            if isinstance(value, (int, float)) and math.isfinite(value)
            else None,
            "exception": (d.get("exception_info") or {}).get("exception_type"),
        }
    return errors


def native_run(run_dir):
    errors = {}
    for result in Path(run_dir).glob("*/native_result.json"):
        d = json.loads(result.read_text())
        value = d.get("native_error") if d.get("status") == "scored" else None
        errors[int(d["task_id"])] = {
            "native_error": value,
            "exception": None if value is not None else d.get("status"),
        }
    return errors


def score_run(errors, reference, task_ids):
    per_task, failures, missing = {}, 0, []
    for tid in task_ids:
        ref = reference[tid]
        entry = errors.get(tid)
        if entry is None:
            missing.append(tid)
        err = entry["native_error"] if entry else None
        imputed = err is None
        if imputed:
            failures += 1
            err = ref["rf_default_error"]
        best = min(ref["best_default_error"], err)
        imp = 0.0 if err == 0 else (err - best) / err * 100.0
        per_task[tid] = {
            "native_error": err,
            "imputed": imputed,
            "improvability": imp,
            "exception": entry["exception"] if entry else "missing",
        }
    by_type = {}
    for tid in task_ids:
        by_type.setdefault(reference[tid]["problem_type"], []).append(
            per_task[tid]["native_error"]
        )
    return {
        "mean_improvability": sum(p["improvability"] for p in per_task.values())
        / len(task_ids),
        "failures_imputed": failures,
        "missing_trials": missing,
        "mean_native_error_by_type": {k: sum(v) / len(v) for k, v in by_type.items()},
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


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--subset", type=Path, required=True)
    parser.add_argument("--harbor", type=Path, nargs="*", default=[])
    parser.add_argument("--native", type=Path, nargs="*", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    reference = load_reference(args.reference)
    subset = json.loads(args.subset.read_text())
    task_ids = (
        [t["openml_task_id"] for t in subset["tasks"]]
        if "tasks" in subset
        else [task_id_of(name) for name in subset["task_names"]]
    )
    sides = {
        "original": [
            score_run(native_run(d), reference, task_ids) for d in args.native
        ],
        "harbor": [score_run(harbor_run(d), reference, task_ids) for d in args.harbor],
    }
    summary = {
        "metric": "mean improvability (%) over parity datasets, lower is better",
        "n_tasks": len(task_ids),
        "runs": {},
    }
    for side, runs in sides.items():
        values = [r["mean_improvability"] for r in runs]
        summary["runs"][side] = {
            "run_dirs": [
                str(p) for p in (args.native if side == "original" else args.harbor)
            ],
            "values": values,
            "mean_sem": "%.4f ± %.4f" % mean_sem(values) if len(values) > 1 else None,
            "failures_imputed": [r["failures_imputed"] for r in runs],
            "missing_trials": [r["missing_trials"] for r in runs],
            "mean_native_error_by_type": [r["mean_native_error_by_type"] for r in runs],
        }
    o, h = sides["original"], sides["harbor"]
    if o and h:
        ov, hv = (
            [r["mean_improvability"] for r in o],
            [r["mean_improvability"] for r in h],
        )
        summary["ranges_overlap"] = max(ov) >= min(hv) and max(hv) >= min(ov)
    summary["per_task"] = {
        reference[tid]["dataset"]: {
            "task_id": tid,
            "problem_type": reference[tid]["problem_type"],
            "metric": reference[tid]["metric"],
            "best_default_error": reference[tid]["best_default_error"],
            "original_errors": [r["per_task"][tid]["native_error"] for r in o],
            "harbor_errors": [r["per_task"][tid]["native_error"] for r in h],
            "original_imputed": [r["per_task"][tid]["imputed"] for r in o],
            "harbor_imputed": [r["per_task"][tid]["imputed"] for r in h],
        }
        for tid in task_ids
    }
    args.output.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({k: summary[k] for k in summary if k != "per_task"}, indent=2))


if __name__ == "__main__":
    main()
