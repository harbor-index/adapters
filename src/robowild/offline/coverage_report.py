"""Audit native replay evidence against the pinned task inventory."""

import argparse
import csv
import hashlib
import json
from pathlib import Path


def audit(directory, index):
    def load(name):
        return json.loads((directory / f"{name}.json").read_text())

    attempt = load("attempt")
    if (
        attempt["mode"] != "replay"
        or attempt["status"] != "completed"
        or attempt["revision"] != "46ecbc348ae44e5399480493577f460fafdc24a8"
    ):
        raise ValueError("Expected a completed pinned replay")
    trajectory = load("trajectory")
    spec = trajectory["spec"]
    digest = hashlib.sha256((directory / "trajectory.json").read_bytes()).hexdigest()
    if attempt.get("trajectory_sha256", digest) != digest:
        raise ValueError("Trajectory changed after submission")
    task = spec["task"]
    key = (task, spec["robot"])
    setup = index[key]
    [job] = load("manifest")["jobs"]
    a = job["assignment"]
    if (
        (task, spec["robot"], spec["mode"], spec["seed"], setup["limit"])
        != (
            a["task_id"],
            a["robot_type"],
            a["control_mode"],
            a["seed"],
            a["call_limit"],
        )
        or task != attempt["task"]
        or attempt.get("robot", spec["robot"]) != spec["robot"]
        or spec["seed"] != 0
        or spec["mode"] != setup["mode"]
    ):
        raise ValueError("Mismatched assignment")
    [(job_id, result)] = load("batch")["jobs"].items()
    if job_id != job["job_id"] or result["task_id"] != task:
        raise ValueError("Batch and manifest do not identify the same trial")
    outcome = result["result"]["trusted_outcome"]
    report = load("report")
    counts = report["job_counts"]
    steps = sum(map(len, trajectory["batches"]))
    if not (
        report["environment"] == "robowild"
        and report["ledger_status"] == "completed"
        and counts["total"]
        == counts["evaluated"]
        == counts["by_status"]["completed"]
        == 1
        and result["status"] == "completed"
        and outcome["steps_used"] == steps
        and 0 < len(trajectory["batches"]) <= setup["limit"]
        and steps > 0
    ):
        raise ValueError("Incomplete native evaluation")
    score = int((directory / "score.txt").read_text())
    if not (
        score in (0, 1)
        and score
        == counts["successful"]
        == report["task_success_rates"][task]["successful"]
        == outcome["success"]
        == outcome["metrics"]["native_evaluation"]["success"]
    ):
        raise ValueError("Inconsistent native scores")
    return key, dict(
        status="verified" if score else "failed",
        steps=steps,
        sha256=digest,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inventory", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("runs", type=Path, nargs="*")
    args = p.parse_args()
    index = {(x["task"], x["robot"]): x for x in json.loads(args.inventory.read_text())}
    if len(index) != 341:
        raise ValueError("Incomplete inventory")
    evidence = {}
    for d in args.runs:
        key, r = audit(d, index)
        if key in evidence:
            raise ValueError(f"Provide a single selected run for {key}")
        evidence[key] = r
    with args.output.open("w", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames="task robot scene family mode limit status steps sha256 instruction".split(),
            extrasaction="ignore",
        )
        w.writeheader()
        for key, item in index.items():
            w.writerow({**item, **evidence.get(key, dict(status="unverified"))})
    print(
        sum(r["status"] == "verified" for r in evidence.values()),
        "verified of",
        len(index),
    )


if __name__ == "__main__":
    main()
