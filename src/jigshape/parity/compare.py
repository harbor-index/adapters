"""Audit original JSONL and Harbor trials. Use one --pair per paired run."""

import argparse
import hashlib
import json
import math
import statistics
import tomllib
from collections import defaultdict
from pathlib import Path

METRICS = (
    "piece_accuracy",
    "exact_match",
    "adjacency_accuracy",
    "shape_compatibility",
    "valid_grid",
)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def validate(scores):
    if (
        type(scores["valid_grid"]) is not bool
        or not all(
            type(scores[k]) in (int, float) and 0 <= scores[k] <= 1
            for k in METRICS[:-1]
        )
        or scores["exact_match"] != int(scores["piece_accuracy"] == 1)
        or (scores["exact_match"] and not scores["valid_grid"])
    ):
        raise ValueError("Inconsistent or missing JigShape metrics")
    return scores


def means(records):
    return {k: statistics.mean(float(m[k]) for m in records) for k in METRICS}


def check_pair(original, job, ids, model):
    raw = {}
    for line in original.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        uid = row["id"]
        if uid in raw or row["failed_call"] or row["model"] != model:
            raise ValueError(
                f"Duplicate or failed original request or wrong model: {uid}"
            )
        validate(row["metrics"])
        raw[uid] = row
    if not ids or set(ids.values()) != raw.keys() or len(raw) != len(ids):
        raise ValueError("Unexpected original task set")
    harbor = {}
    lengths = {"original": 0, "harbor": 0}
    for f in job.glob("*/result.json"):
        trial = read(f)
        name = trial["task_name"]
        if (
            name not in ids
            or ids[name] in harbor
            or trial["exception_info"]
            or not trial["reward_valid"]
        ):
            raise ValueError(f"Unexpected, duplicate or failed Harbor trial: {name}")
        uid = ids[name]
        log = read(f.parent / "agent/request.json")
        if log["failed_call"] or log["model"] != model:
            raise ValueError(f"Failed Harbor request or wrong model: {name}")
        for k in ("served_model", "payload_sha256"):
            if not log[k] or log[k] != raw[uid][k]:
                raise ValueError(f"{k} mismatch: {name}")
        lengths["original"] += raw[uid].get("finish_reason") == "length"
        lengths["harbor"] += log.get("finish_reason") == "length"
        scores = validate(read(f.parent / "verifier/metrics.json"))
        if trial["verifier_result"]["rewards"]["reward"] != scores["piece_accuracy"]:
            raise ValueError(f"Harbor reward mismatch: {name}")
        harbor[uid] = scores
    if raw.keys() != harbor.keys():
        raise ValueError("Incomplete Harbor job")
    groups = defaultdict(list)
    for uid in raw:
        groups[uid.split("/")[0]].append(uid)
    requests = sorted((uid, r["payload_sha256"]) for uid, r in raw.items())
    return {
        "request_set_sha256": hashlib.sha256(json.dumps(requests).encode()).hexdigest(),
        "snapshots": sorted({r["served_model"] for r in raw.values()}),
        "length_limited": lengths,
        "original": means([v["metrics"] for v in raw.values()]),
        "harbor": means(list(harbor.values())),
        "per_grid": {
            name: {
                "size": len(members),
                "original": means([raw[uid]["metrics"] for uid in members]),
                "harbor": means([harbor[uid] for uid in members]),
            }
            for name, members in sorted(groups.items())
        },
        "disagreements": {
            k: sum(raw[uid]["metrics"][k] != harbor[uid][k] for uid in raw)
            for k in METRICS
        },
    }


def summarize(pairs):
    if len({snapshot for p in pairs for snapshot in p["snapshots"]}) != 1:
        raise ValueError("Expected one model snapshot")
    if len({p["request_set_sha256"] for p in pairs}) != 1:
        raise ValueError("Request set changed between runs")
    summary = {"pairs": pairs}
    if len(pairs) < 2:
        return summary
    for k in METRICS:
        result = {}
        for side in ("original", "harbor"):
            vals = [p[side][k] for p in pairs]
            result[side] = {
                "runs": vals,
                "mean": statistics.mean(vals),
                "sem": statistics.stdev(vals) / math.sqrt(len(vals)),
            }
        a, b = result["original"]["runs"], result["harbor"]["runs"]
        result["ranges_overlap"] = max(a) >= min(b) and max(b) >= min(a)
        result["paired_run_mse"] = statistics.mean(
            (x - y) ** 2 for x, y in zip(a, b, strict=True)
        )
        summary[k] = result
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--pair", type=Path, nargs=2, action="append", required=True)
    args = parser.parse_args()
    for paths in zip(*args.pair, strict=True):
        if len({p.resolve() for p in paths}) != len(paths):
            parser.error("Expected separate paths for each run")
    tasks = [
        tomllib.loads(p.read_text(encoding="utf-8"))
        for p in args.tasks.glob("*/task.toml")
    ]
    ids = {t["task"]["name"]: t["metadata"]["source_id"] for t in tasks}
    if not tasks or len(tasks) != len(ids) or len(set(ids.values())) != len(ids):
        parser.error("Expected unique tasks and source IDs")
    pairs = [check_pair(raw, job, ids, args.model) for raw, job in args.pair]
    print(json.dumps({"size": len(tasks), **summarize(pairs)}, indent=2))


if __name__ == "__main__":
    main()
