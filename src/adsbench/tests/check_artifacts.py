"""Audit one local, single-sample Harbor 0.30.0 job before reporting a score."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ANSWER = "/workspace/answer.json"
NAMESPACE = "parallel-ai"
TASKS = {f"adsbench-t{i:02d}" for i in range(1, 26)}


def read(path: Path):
    return json.loads(path.read_bytes())


def locked_tasks(job: Path) -> dict[str, str]:
    digests = {}
    for trial in read(job / "lock.json")["trials"]:
        task = trial["task"]
        name = task["name"]
        if name in digests or not re.fullmatch(r"sha256:[0-9a-f]{64}", task["digest"]):
            raise ValueError(f"{job}: duplicate task or invalid digest for {name}")
        digests[name] = task["digest"]
    return digests


def check_job(
    job: Path,
    task_ids: list[str] | None = None,
    *,
    compare_with: Path | None = None,
    confirmed_missing: tuple[str, ...] = (),
) -> int:
    expected = TASKS if task_ids is None else set(task_ids)
    if (
        not expected
        or not expected <= TASKS
        or (task_ids is not None and len(task_ids) != len(expected))
    ):
        raise ValueError("Use distinct task IDs from the test split")
    if (
        len(set(confirmed_missing)) != len(confirmed_missing)
        or not set(confirmed_missing) <= expected
    ):
        raise ValueError("Use distinct IDs from this run for confirmed omissions")
    summary = read(job / "result.json")
    stats = summary["stats"]
    results = sorted(job.glob("*/result.json"))
    if (
        not summary["finished_at"]
        or summary["n_total_trials"] != len(expected)
        or stats["n_completed_trials"] != len(expected)
        or len(results) != len(expected)
        or stats["n_cancelled_trials"]
        or stats["n_retries"]
    ):
        raise ValueError(
            f"{job}: expected {len(expected)} completed trials without retries or cancellations"
        )

    tasks = locked_tasks(job)
    if tasks.keys() != expected:
        raise ValueError(f"{job}: lock does not match the requested task IDs")
    if compare_with and tasks != locked_tasks(compare_with):
        raise ValueError(
            f"{job}: different task IDs or content digests from {compare_with}"
        )

    missing = []
    timeouts = 0
    for result in results:
        trial = result.parent
        record = read(result)
        task = read(trial / "lock.json")["task"]
        name = task["name"]
        if (
            name not in tasks
            or tasks[name] != task["digest"]
            or record["task_name"] != f"{NAMESPACE}/{name}"
            or record["trial_name"] != trial.name
        ):
            raise ValueError(f"{trial}: mismatched or duplicate trial")

        del tasks[name]

        # Harbor includes errored trials in n_completed_trials. A timed-out
        # solver can still have a valid, already submitted answer.
        error = record["exception_info"]
        if error is not None:
            if error["exception_type"] != "AgentTimeoutError":
                raise ValueError(
                    f"{trial}: {error['exception_type']} requires inspection"
                )
            timeouts += 1
        rewards = (record["verifier_result"] or {}).get("rewards") or {}
        score = rewards.get("reward")
        if (
            not record["finished_at"]
            or record["reward_valid"] is not True
            or type(score) not in (int, float)
            or score not in (0, 1)
            or (trial / "verifier/reward.txt").read_text().strip() != str(int(score))
        ):
            raise ValueError(f"{trial}: missing, invalid or inconsistent reward")

        entries = read(trial / "artifacts/manifest.json")
        answers = [entry for entry in entries if entry["source"] == ANSWER]
        destination = "artifacts" + ANSWER
        file = trial / destination
        if (
            len(answers) != 1
            or answers[0]["type"] != "file"
            or answers[0]["destination"] != destination
            or file.is_symlink()
        ):
            raise ValueError(f"{trial}: invalid answer manifest or path")
        if name in confirmed_missing:
            if score != 0 or file.exists() or answers[0]["status"] != "failed":
                raise ValueError(f"{trial}: inconsistent confirmed omission")
        elif answers[0]["status"] != "ok" or not file.is_file():
            missing.append(trial.name)

    if stats["n_errored_trials"] != timeouts:
        raise ValueError(f"{job}: unexplained trial errors")
    if missing:
        raise ValueError(f"Check {ANSWER} collection for: {', '.join(missing)}")
    return len(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    parser.add_argument(
        "--task-ids", nargs="+", help="Exact pilot IDs. Defaults to the full split."
    )
    parser.add_argument(
        "--compare-with", type=Path, help="Job with the expected task digests"
    )
    parser.add_argument(
        "--confirmed-missing",
        nargs="+",
        default=(),
        help="IDs independently confirmed to have made no submission",
    )
    args = parser.parse_args()
    try:
        count = check_job(
            args.job,
            args.task_ids,
            compare_with=args.compare_with,
            confirmed_missing=tuple(args.confirmed_missing),
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(
        f"Verified {count} trials, including {len(args.confirmed_missing)} confirmed omissions."
    )
