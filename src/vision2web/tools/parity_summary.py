"""Compare complete Vision2Web native and Harbor runs on the same pilot or parity split.

Keep native run.json at the run root for a single run of the entire split. When
collecting one native job per task, copy each original run.json beside its
metrics/<level>/<name>/metrics.json. Keep each Harbor <trial>/result.json beside
<trial>/verifier/metrics.json. Both receipts are required for paired evidence.
"""

import argparse
import json
import math
import re
from operator import itemgetter
from pathlib import Path
from statistics import fmean, stdev

from vision2web.adapter import slug
from vision2web.metrics import LEVELS, aggregate, task_reward
from vision2web.sources import PACKAGE_DIR

MANIFEST = PACKAGE_DIR / "data/parity_subset.json"
CODING_ENV_KEYS = ("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", "API_TIMEOUT_MS")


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


def evidence_json(path, root):
    if not path.is_file():
        raise ValueError(f"Missing evidence: {path}")
    if any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(root)):
        raise ValueError(f"Symlink in evidence path: {path}")
    return read_json(path)


def consistent(config, key, value):
    if config.setdefault(key, value) != value:
        raise ValueError(f"Missing or inconsistent generation setting: {key}")


def required_text(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing generation setting: {key}")
    return value


def required_object(obj, key):
    value = obj.get(key)
    if not isinstance(value, dict):
        raise TypeError(f"Expected evidence object: {key}")
    return value


def check_coding_env(env, generation):
    # Harbor's agent environment can also contain credentials. Read only these two settings.
    if not isinstance(env, dict):
        raise TypeError("Expected a coding environment object")
    overrides = {key: env[key] for key in CODING_ENV_KEYS if key in env}
    if any(
        not isinstance(value, str) or not value.isascii() or not value.isdecimal()
        for value in overrides.values()
    ):
        raise ValueError("Invalid coding environment override")
    consistent(generation, "coding_env_overrides", overrides)


def check_native(receipt, ids, manifest, generation):
    selected = receipt.get("task_ids")
    if (
        receipt.get("mode") != "generation"
        or not isinstance(selected, list)
        or not all(isinstance(key, str) for key in selected)
        or len(selected) != len(ids)
        or set(selected) != set(ids)
    ):
        raise ValueError("Native receipt does not describe generation for the selected tasks")
    for field in ("upstream_revision", "dataset_revision"):
        if field in manifest and receipt.get(field) != manifest[field]:
            raise ValueError(f"Native {field} differs from the manifest")
    consistent(generation, "coding_model", required_text(receipt, "coding_model"))
    check_coding_env(receipt.get("coding_env_overrides", {}), generation)
    for field in ("cpus", "memory_mb", "timeout_sec"):
        value = receipt.get(field)
        if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"Invalid native {field}")
        consistent(generation, field, value)
    # Older upstream runner records may contain only the image tag.
    consistent(generation, "native_runtime_image", required_text(receipt, "runtime_image"))
    if "runtime_image_id" in receipt:
        consistent(
            generation, "native_runtime_image_id", required_text(receipt, "runtime_image_id")
        )


def check_harbor(trial, path, task, record, generation, trial_ids):
    if trial.get("exception_info") is not None:
        raise ValueError(f"Harbor trial reported an exception: {path}")
    if (
        "exception_info" not in trial
        or not isinstance(trial.get("finished_at"), str)
        or not trial["finished_at"]
    ):
        raise ValueError(f"Harbor trial did not record completion: {path}")
    if trial.get("reward_valid", True) is not True:
        raise ValueError(f"Harbor trial reported an invalid reward: {path}")
    slug_name = slug(task)
    if trial.get("task_name") not in (slug_name, f"zai-org/{slug_name}"):
        raise ValueError(f"Harbor task name does not match metrics: {path}")
    if trial.get("trial_name") != path.parent.name:
        raise ValueError(f"Harbor trial name does not match directory: {path}")
    trial_id = trial.get("id")
    if not isinstance(trial_id, str) or not trial_id or trial_id in trial_ids:
        raise ValueError(f"Missing or repeated Harbor trial ID: {path}")
    trial_ids.add(trial_id)
    agent = required_object(trial, "agent_info")
    if agent.get("name") != "claude-code":
        raise ValueError(f"Expected a Claude Code generation trial: {path}")
    consistent(generation, "harbor_agent_version", required_text(agent, "version"))
    trial_config = required_object(trial, "config")
    config = required_object(trial_config, "agent")
    if config.get("name") != "claude-code":
        raise ValueError(f"Missing Harbor Claude Code generation configuration: {path}")
    if config.get("resume_trajectory") or config.get("load_trajectory"):
        raise ValueError(f"Harbor trial reused a trajectory: {path}")
    consistent(generation, "coding_model", required_text(config, "model_name"))
    check_coding_env(config.get("env", {}), generation)
    # A null Harbor override inherits the generated task's limits.
    env = trial_config.get("environment") or {}
    for key, override in (
        ("cpus", env.get("override_cpus")),
        ("memory_mb", env.get("override_memory_mb")),
        ("timeout_sec", config.get("override_timeout_sec")),
    ):
        if override is not None:
            if type(override) not in (float, int):
                raise ValueError(f"Invalid Harbor resource override: {key}")
            consistent(generation, key, override)
    if agent.get("model_info") is not None:
        reported = required_object(agent, "model_info")
        consistent(generation, "coding_model", required_text(reported, "name"))
    rewards = required_object(required_object(trial, "verifier_result"), "rewards")
    reward = rewards.get("reward")
    if (
        type(reward) not in (float, int)
        or not 0 <= reward <= 1
        or not math.isclose(reward, task_reward(record), rel_tol=0, abs_tol=1e-9)
    ):
        raise ValueError(f"Harbor reward differs from verifier metrics: {path}")


def load_run(side, root, expected, manifest, generation=None, trial_ids=None):
    if not root.is_dir():
        raise ValueError(f"Missing {side} run directory: {root}")
    pattern = "metrics/*/*" if side == "original" else "*/verifier"
    # Only runner-owned output locations. A submitted website can contain arbitrary JSON.
    for failure in root.glob(f"{pattern}/failure.json"):
        raise ValueError(f"Run contains an ungraded failure: {failure}")
    generation = {} if generation is None else generation
    trial_ids = set() if trial_ids is None else trial_ids
    native_root_receipt = root / "run.json"
    root_receipt = None
    if side == "original" and native_root_receipt.exists():
        if next(root.glob(f"{pattern}/run.json"), None) is not None:
            raise ValueError(f"Ambiguous native run and per-task receipts: {root}")
        root_receipt = evidence_json(native_root_receipt, root)
        check_native(root_receipt, expected, manifest, generation)
    if side == "harbor":
        if next(root.glob("*/exception.txt"), None) is not None:
            raise ValueError(f"Harbor run contains a trial exception: {root}")
        for result in root.glob("*/result.json"):
            if not (result.parent / "verifier" / "metrics.json").is_file():
                raise ValueError(f"Harbor trial has no verifier metrics: {result}")

    records = {}
    for path in sorted(root.glob(f"{pattern}/metrics.json")):
        record = evidence_json(path, root)
        task_id = validate_record(record, expected)
        if side == "original" and path.parent.relative_to(root / "metrics").as_posix() != task_id:
            raise ValueError(f"Task ID does not match native result path: {path}")
        if task_id in records:
            raise ValueError(f"Duplicate task {task_id} in {root}")
        if side == "original":
            receipt = root_receipt
            if receipt is None:
                receipt = evidence_json(path.with_name("run.json"), root)
                check_native(receipt, [task_id], manifest, generation)
            roles = {"visual_model": "VISUAL_MODEL"}
            if record["level"] != "webpage":
                roles["functional_model"] = "FUNCTIONAL_MODEL"
            for field, role in roles.items():
                if required_text(receipt, field) != required_object(record, "judge_models").get(
                    role
                ):
                    raise ValueError(
                        f"Native receipt and metric judge IDs differ: {task_id} ({role})"
                    )
        else:
            result = path.parent.parent / "result.json"
            check_harbor(
                evidence_json(result, root),
                result,
                expected[task_id],
                record,
                generation,
                trial_ids,
            )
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


def diagnostics(tasks, levels, failures):
    """Rank observed gaps on the 0–1 reward scale and locate one-sided failures."""
    scores = {key: task["score"] for key, task in tasks.items()}
    ranked = sorted(scores, key=lambda key: (-abs(scores[key]["harbor_minus_original"]), key))
    one_sided = []
    for index, (original, harbor) in enumerate(
        zip(failures["original"], failures["harbor"], strict=True), 1
    ):
        one_sided.append(
            {
                "round": index,
                "original_only": sorted(set(original) - set(harbor)),
                "harbor_only": sorted(set(harbor) - set(original)),
            }
        )
    return {
        "largest_task_mean_gaps": [
            {
                "id": key,
                "original_mean": scores[key]["original"]["mean"],
                "harbor_mean": scores[key]["harbor"]["mean"],
                "harbor_minus_original": scores[key]["harbor_minus_original"],
            }
            for key in ranked[:5]
            if scores[key]["harbor_minus_original"] != 0
        ],
        "pooled_harbor_minus_original_by_level": {
            level: {
                metric: result["harbor_minus_original"] for metric, result in row["pooled"].items()
            }
            for level, row in levels.items()
        },
        "one_sided_deployment_failures": one_sided,
    }


def summarize(split, original_dirs, harbor_dirs, manifest):
    count = len(original_dirs)
    if count != len(harbor_dirs) or not 1 <= count <= (1 if split == "pilot" else 3):
        raise ValueError("Expected paired runs: one per side for pilot, one to three for parity")
    roots = [path.resolve() for path in (*original_dirs, *harbor_dirs)]
    if len(set(roots)) != len(roots):
        raise ValueError("A run directory cannot be reused")
    tasks = {task["id"]: task for task in manifest["tasks"]}
    expected = {key: tasks[key] for key in manifest["pilot_ids"]} if split == "pilot" else tasks
    generation, trial_ids = {}, set()
    runs = {
        side: [load_run(side, root, expected, manifest, generation, trial_ids) for root in rounds]
        for side, rounds in (("original", roots[:count]), ("harbor", roots[count:]))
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
    failures = {
        side: [
            sorted(key for key, row in run.items() if row["status"] == "deployment_failed")
            for run in side_runs
        ]
        for side, side_runs in runs.items()
    }
    return {
        "split": split,
        "tasks_per_run": len(expected),
        "runs_per_side": count,
        "generation": {"agent": "claude-code", **generation},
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
        "deployment_failures": failures,
        "diagnostics": diagnostics(task_results, levels, failures),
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
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
