"""Compare complete Vision2Web native and Harbor runs on the same pilot or parity split."""

import argparse
import json
import math
import re
from operator import itemgetter
from pathlib import Path
from statistics import fmean, stdev

from vision2web.metrics import LEVELS, aggregate, task_reward
from vision2web.sources import PACKAGE_DIR

MANIFEST = PACKAGE_DIR / "data/parity_subset.json"


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Repeated JSON key: {key!r}")
        result[key] = value
    return result


def read_json(path):
    try:
        data = json.loads(path.read_text(), object_pairs_hook=unique_keys)
        if not isinstance(data, dict):
            raise TypeError("Expected a JSON object")
        return data
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def validate_record(record, expected):
    task_id = record.get("id")
    if not isinstance(task_id, str) or task_id not in expected:
        raise ValueError(f"Unexpected task ID {task_id!r}")
    task = expected[task_id]
    if record.get("level") != task["level"]:
        raise ValueError(f"{task_id}: incorrect level")
    status = record.get("status")
    success = status == "graded"
    if status not in ("graded", "deployment_failed") or record.get("success") is not success:
        raise ValueError(f"{task_id}: unavailable or inconsistent grading status")
    prototypes, cases = record.get("prototypes"), record.get("function")
    prototype_names = {Path(filename).stem for filename in task["prototypes"]}
    if not isinstance(prototypes, dict) or set(prototypes) != prototype_names:
        raise ValueError(f"{task_id}: prototype names do not match the manifest")
    if not isinstance(cases, dict) or len(cases) != task["num_test_cases"]:
        raise ValueError(f"{task_id}: wrong validated functional-case count")
    for key, value in cases.items():
        match = re.fullmatch(r"workflow_(0|[1-9]\d*):test_case_(0|[1-9]\d*)", key)
        if not match or int(match[1]) >= task["workflow_steps"]:
            raise ValueError(f"{task_id}: invalid functional-case key {key!r}")
        if value not in (0, 1):
            raise ValueError(f"{task_id}: expected binary functional verdict for {key}")
    for value in (*prototypes.values(), *cases.values()):
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError(f"{task_id}: invalid numeric score {value!r}")
        if status == "deployment_failed" and value != 0:
            raise ValueError(f"{task_id}: failed deployment has a nonzero score")
    return task_id


def load_run(side, root, expected, manifest):
    if not root.is_dir():
        raise ValueError(f"Missing {side} run directory: {root}")
    pattern = "metrics/*/*" if side == "original" else "*/verifier"
    # Only runner-owned output locations. A submitted website can contain arbitrary JSON.
    for failure in root.glob(f"{pattern}/failure.json"):
        raise ValueError(f"Run contains an ungraded failure: {failure}")
    if side == "original" and (root / "run.json").exists():
        receipt = read_json(root / "run.json")
        if receipt.get("mode") != "generation" or set(receipt.get("task_ids", [])) != set(expected):
            raise ValueError(f"Native receipt does not describe generation on this split: {root}")
        for revision in ("upstream_revision", "dataset_revision"):
            if revision in manifest and receipt.get(revision) != manifest[revision]:
                raise ValueError(f"Native {revision} differs from the manifest: {root}")
    if side == "harbor":
        for result in root.glob("*/result.json"):
            trial = read_json(result)
            if trial.get("exception_info") is not None:
                raise ValueError(f"Harbor trial reported an exception: {result}")
            if (trial.get("agent_info") or {}).get("name") == "oracle":
                raise ValueError(f"Oracle trial cannot count toward generation parity: {result}")
            if not (result.parent / "verifier" / "metrics.json").is_file():
                raise ValueError(f"Harbor trial has no verifier metrics: {result}")

    records = {}
    for path in sorted(root.glob(f"{pattern}/metrics.json")):
        if any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(root)):
            raise ValueError(f"Symlink in metrics path: {path}")
        record = read_json(path)
        task_id = validate_record(record, expected)
        if side == "original" and path.parent.relative_to(root / "metrics").as_posix() != task_id:
            raise ValueError(f"Task ID does not match native result path: {path}")
        if task_id in records:
            raise ValueError(f"Duplicate task {task_id} in {root}")
        records[task_id] = record
    missing = expected.keys() - records.keys()
    if missing:
        raise ValueError(f"Incomplete {side} run {root}: missing {', '.join(sorted(missing))}")
    return records


def distribution(values):
    return {
        "runs": values,
        "mean": fmean(values),
        "sem": stdev(values) / math.sqrt(len(values)) if len(values) > 1 else None,
    }


def comparison(runs, measure):
    original = [measure(run) for run in runs["original"]]
    harbor = [measure(run) for run in runs["harbor"]]
    return {
        "original": distribution(original),
        "harbor": distribution(harbor),
        "harbor_minus_original": fmean(harbor) - fmean(original),
        "ranges_overlap": min(original) <= max(harbor) and min(harbor) <= max(original),
    }


def judge_models(records):
    models = {}
    for row in records:
        config = row.get("judge_models")
        roles = (
            ("VISUAL_MODEL",) if row["level"] == "webpage" else ("VISUAL_MODEL", "FUNCTIONAL_MODEL")
        )
        for role in roles:
            model = config.get(role) if isinstance(config, dict) else None
            if not isinstance(model, str) or not model.strip():
                raise ValueError(f"{row['id']}: missing judge ID for {role}")
            if models.setdefault(role, model) != model:
                raise ValueError(f"{row['id']}: inconsistent judge ID for {role}")
    return models


def summarize(split, original_dirs, harbor_dirs, manifest):
    count = len(original_dirs)
    if count != len(harbor_dirs) or not 1 <= count <= (1 if split == "pilot" else 3):
        raise ValueError("Expected paired runs: one per side for pilot, one to three for parity")
    roots = [path.resolve() for path in (*original_dirs, *harbor_dirs)]
    if len(set(roots)) != len(roots):
        raise ValueError("A run directory cannot be reused")
    tasks = {task["id"]: task for task in manifest["tasks"]}
    expected = {key: tasks[key] for key in manifest["pilot_ids"]} if split == "pilot" else tasks
    runs = {
        "original": [load_run("original", root, expected, manifest) for root in roots[:count]],
        "harbor": [load_run("harbor", root, expected, manifest) for root in roots[count:]],
    }

    pooled = {
        side: [aggregate(list(run.values())) for run in side_runs]
        for side, side_runs in runs.items()
    }
    overall = comparison(pooled, lambda run: run["overall"])
    task_results = {}
    for task_id, task in expected.items():
        rows = {side: [run[task_id] for run in side_runs] for side, side_runs in runs.items()}
        case_keys = rows["original"][0]["function"].keys()
        metrics = {"score": task_reward, "visual": lambda r: fmean(r["prototypes"].values())}
        if task["num_test_cases"]:
            metrics["functional"] = lambda r: fmean(r["function"].values())
        for side_rows in rows.values():
            if any(row["function"].keys() != case_keys for row in side_rows):
                raise ValueError(f"{task_id}: functional-case keys differ across runs")
        task_results[task_id] = {
            metric: comparison(rows, calculate) for metric, calculate in metrics.items()
        }

    levels = {}
    for level in LEVELS:
        ids = [key for key, row in expected.items() if row["level"] == level]
        metrics = ["score", "visual"] if level == "webpage" else ["score", "visual", "functional"]
        level_rows = {
            side: [run["levels"][level] for run in side_runs] for side, side_runs in pooled.items()
        }
        levels[level] = {
            "tasks": len(ids),
            "prototypes": sum(len(expected[key]["prototypes"]) for key in ids),
            "functional_cases": sum(expected[key]["num_test_cases"] for key in ids),
            "pooled": {metric: comparison(level_rows, itemgetter(metric)) for metric in metrics},
            "task_mean_mse": {
                metric: fmean(
                    task_results[key][metric]["harbor_minus_original"] ** 2 for key in ids
                )
                for metric in metrics
            },
        }
    mse = fmean(task["score"]["harbor_minus_original"] ** 2 for task in task_results.values())
    return {
        "split": split,
        "tasks_per_run": len(expected),
        "runs_per_side": count,
        "judge_models": judge_models(
            row for side_runs in runs.values() for run in side_runs for row in run.values()
        ),
        "overall": overall,
        "formal_range_match": overall["ranges_overlap"]
        if split == "parity" and count == 3
        else None,
        "task_mean_mse": mse,
        "task_mean_rmse": math.sqrt(mse),
        "levels": levels,
        "tasks": task_results,
        "deployment_failures": {
            side: [
                sorted(key for key, row in run.items() if row["status"] == "deployment_failed")
                for run in side_runs
            ]
            for side, side_runs in runs.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", required=True, choices=("pilot", "parity"))
    parser.add_argument(
        "--original",
        type=Path,
        action="append",
        required=True,
        help="Native run root containing metrics/. Repeat in run order.",
    )
    parser.add_argument(
        "--harbor",
        type=Path,
        action="append",
        required=True,
        help="Harbor job root containing trial directories. Repeat in run order.",
    )
    args = parser.parse_args()
    try:
        report = summarize(args.split, args.original, args.harbor, read_json(MANIFEST))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
