"""Cross-check original JSONL and Harbor jobs before reporting parity.

Use one --pair ORIGINAL_JSONL HARBOR_JOB_DIR per run, in chronological order.
Pass the same --tasks directory used for the Harbor job and --model as for both
runners. A single pair is a sanity check only. No requests are made here.
"""

import argparse
import hashlib
import json
import math
import statistics
import tomllib
from pathlib import Path


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_pair(original, job, ids, model):
    raw = {}
    for line in original.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        key = row["id"]
        if key in raw or row["failed_call"] or type(row["correct"]) is not bool:
            raise ValueError(f"Duplicate or failed raw prediction: {key}")
        raw[key] = row
    if raw.keys() != set(ids.values()):
        raise ValueError("Raw questions differ from the selected task set")

    results = {}
    auxiliary = {}
    lengths = {"original": 0, "harbor": 0}
    for path in job.glob("*/result.json"):
        trial = read_json(path)
        name = trial["task_name"]
        if (
            name not in ids
            or name in results
            or trial["exception_info"]
            or not trial["reward_valid"]
        ):
            raise ValueError(f"Unexpected, duplicate, or failed Harbor trial: {name}")
        log = read_json(path.parent / "agent/request.json")
        source = raw[ids[name]]
        if log["failed_call"] or log["model"] != model or source["model"] != model:
            raise ValueError(f"Failed request or incorrect model: {name}")
        for field in ("served_model", "payload_sha256"):
            if not log[field] or log[field] != source[field]:
                raise ValueError(f"{field} mismatch: {name}")
        lengths["original"] += source.get("finish_reason") == "length"
        lengths["harbor"] += log.get("finish_reason") == "length"
        reward = trial["verifier_result"]["rewards"]["reward"]
        if reward not in (0, 1):
            raise ValueError(f"Invalid reward for {name}")
        pairwise = read_json(path.parent / "verifier/pairwise.json")[
            "pairwise_accuracy"
        ]
        if not 0 <= pairwise <= 1 or not 0 <= source["pairwise"] <= 1:
            raise ValueError(f"Invalid pairwise accuracy for {name}")
        auxiliary[name] = pairwise
        results[name] = reward
    if results.keys() != ids.keys():
        raise ValueError("Incomplete Harbor job")
    groups = {}
    for name, uid in ids.items():
        groups.setdefault(raw[uid]["task"], []).append(name)
    # Pairwise equality alone cannot detect a change made to both paths between runs.
    requests = sorted((uid, row["payload_sha256"]) for uid, row in raw.items())
    return {
        "request_set_sha256": hashlib.sha256(json.dumps(requests).encode()).hexdigest(),
        "length_limited": lengths,
        "by_task": {
            level: {
                "size": len(names),
                "original": statistics.mean(int(raw[ids[k]]["correct"]) for k in names),
                "harbor": statistics.mean(results[k] for k in names),
            }
            for level, names in sorted(groups.items())
        },
        "original": statistics.mean(int(r["correct"]) for r in raw.values()),
        "harbor": statistics.mean(results.values()),
        "original_pairwise": statistics.mean(r["pairwise"] for r in raw.values()),
        "harbor_pairwise": statistics.mean(auxiliary.values()),
        "disagreements": sum(raw[ids[k]]["correct"] != v for k, v in results.items()),
        "snapshots": sorted({r["served_model"] for r in raw.values()}),
    }


def summarize(pairs):
    if len({s for pair in pairs for s in pair["snapshots"]}) != 1:
        raise ValueError("Multiple model snapshots in the supplied runs")
    if len({p["request_set_sha256"] for p in pairs}) != 1:
        raise ValueError("Request payloads changed between runs")
    summary = {"pairs": pairs}
    if len(pairs) >= 2:
        for side in ("original", "harbor", "original_pairwise", "harbor_pairwise"):
            runs = [p[side] for p in pairs]
            summary[side] = {
                "runs": runs,
                "mean": statistics.mean(runs),
                "sem": statistics.stdev(runs) / math.sqrt(len(runs)),
            }
        for suffix in ("", "_pairwise"):
            a, b = (
                summary["original" + suffix]["runs"],
                summary["harbor" + suffix]["runs"],
            )
            summary["ranges_overlap" + suffix] = max(a) >= min(b) and max(b) >= min(a)
            summary["paired_run_mse" + suffix] = statistics.mean(
                (x - y) ** 2 for x, y in zip(a, b, strict=True)
            )
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--pair", type=Path, nargs=2, action="append", required=True)
    args = parser.parse_args()
    for paths in zip(*args.pair, strict=True):
        if len({p.resolve() for p in paths}) != len(paths):
            parser.error("Each run requires distinct original and Harbor output paths")
    tasks = [
        tomllib.loads(f.read_text(encoding="utf-8"))
        for f in args.tasks.glob("*/task.toml")
    ]
    ids = {t["task"]["name"]: t["metadata"]["source_id"] for t in tasks}
    if not tasks or len(tasks) != len(ids) or len(set(ids.values())) != len(ids):
        parser.error("Expected a nonempty task directory with unique IDs")
    pairs = [check_pair(raw, job, ids, args.model) for raw, job in args.pair]
    print(json.dumps({"size": len(ids), **summarize(pairs)}, indent=2))


if __name__ == "__main__":
    main()
