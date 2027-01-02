"""Report variant-weighted AgentOrch metrics for a verified task inventory."""

import argparse
import json
import math
from pathlib import Path
from statistics import mean

METRICS = (
    "orchestration_accuracy",
    "execution_trace_accuracy",
    "side_effect_accuracy",
    "terminal_output_accuracy",
    "final_accuracy",
)


def read_inventory(dataset: Path) -> dict[str, set[str]]:
    tasks = {}
    for path in sorted(dataset.glob("agentorch-*/tests/task.json")):
        record = json.loads(path.read_text())
        name = path.parents[1].name
        recipe = record["recipe"]
        variants = record["variants"]
        if (
            name != f"agentorch-{recipe}"
            or not variants
            or len(set(variants)) != len(variants)
        ):
            raise ValueError(f"Invalid generated task record: {path}")
        tasks[name] = {f"{recipe}__v{int(variant):02d}" for variant in variants}
    if not tasks:
        raise ValueError(f"No generated AgentOrch tasks in {dataset}")
    return tasks


def harbor_rows(job: Path, inventory: dict[str, set[str]]) -> list[dict]:
    by_task = {}
    for path in sorted(job.glob("*/result.json")):
        trial = json.loads(path.read_text())
        name = str(trial.get("task_name", "")).removeprefix("workato/")
        if name not in inventory:
            raise ValueError(f"Unexpected task {name!r} in {path}")
        if name in by_task:
            raise ValueError(f"Duplicate Harbor trial for {name}")
        if trial.get("exception_info") or not (trial.get("verifier_result") or {}).get(
            "rewards"
        ):
            raise ValueError(f"Trial for {name} has no valid score: {path}")
        rows = json.loads((path.parent / "verifier" / "variants.json").read_text())
        identities = [row["task_id"] for row in rows]
        if (
            len(set(identities)) != len(identities)
            or set(identities) != inventory[name]
        ):
            raise ValueError(f"Variant inventory mismatch for {name}")
        by_task[name] = rows
    missing = inventory.keys() - by_task.keys()
    if missing:
        raise ValueError(f"Missing Harbor trials: {', '.join(sorted(missing))}")
    return [row for rows in by_task.values() for row in rows]


def summarize(rows: list[dict], sops: int) -> dict:
    if not rows:
        raise ValueError("No scored variants")
    for row in rows:
        if row["status"] not in {"ok", "plan_error"}:
            raise ValueError(f"Unscored status {row['status']} for {row['task_id']}")
        for metric in METRICS:
            value = row.get(metric)
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or not 0 <= value <= 1
            ):
                raise ValueError(f"Invalid {metric} for {row['task_id']}")
    return {
        "sops": sops,
        "variants": len(rows),
        "full_reward_variants": sum(row["orchestration_accuracy"] == 1 for row in rows),
        **{metric: mean(row[metric] for row in rows) for metric in METRICS},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument("--dataset-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        inventory = read_inventory(args.dataset_dir)
        result = summarize(harbor_rows(args.job, inventory), len(inventory))
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
