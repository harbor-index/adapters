"""Summarize matched runs after both sides finish the approved parity subset."""
import argparse
import json
import math
from pathlib import Path
from statistics import mean, stdev

from human_behavior_bench.adapter import PACKAGE
from human_behavior_bench.protocol import aggregate_cases


def load_run(directory, harbor, ids):
    if harbor:
        result = json.loads((directory / "result.json").read_text())
        if not result["finished_at"] or result["stats"]["n_errored_trials"]:
            raise ValueError(f"Unfinished or errored Harbor job: {directory}")
        paths = directory.glob("*/verifier/case_result.json")
    else:
        paths = directory.glob("hbb-*.json")
    rows = [json.loads(path.read_text()) for path in paths]
    if len(rows) != len(ids) or {r["case_id"] for r in rows} != ids:
        raise ValueError(f"Expected one result per fixed parity case in {directory}")
    categories = sorted({r["category"] for r in rows})
    metrics = {k: aggregate_cases([r for r in rows if r["category"] == k])["reward"]
               for k in categories}
    metrics["public_subset_case_mean"] = mean(r["reward"] for r in rows)
    return metrics


def describe(scores):
    return {"runs": scores, "mean": mean(scores), "sample_sem": stdev(scores)/math.sqrt(len(scores))}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--original", type=Path, nargs="+", required=True)
    p.add_argument("--harbor", type=Path, nargs="+", required=True)
    args = p.parse_args()
    if any(len({p.resolve() for p in side}) != len(side) for side in (args.original, args.harbor)):
        p.error("Specify distinct run directories for each repetition")
    if len(args.original) < 2 or len(args.original) != len(args.harbor):
        p.error("Supply at least two paired run directories per side, in run order")
    ids = set(json.loads((PACKAGE / "parity_ids.json").read_text()))
    upstream = [load_run(path, False, ids) for path in args.original]
    harbor = [load_run(path, True, ids) for path in args.harbor]
    out = {}
    for metric in upstream[0]:
        a, b = [r[metric] for r in upstream], [r[metric] for r in harbor]
        out[metric] = {"original": describe(a), "harbor": describe(b),
                       "paired_run_mse": mean((x-y)**2 for x,y in zip(a,b)),
                       "ranges_overlap": max(min(a),min(b)) <= min(max(a),max(b))}
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
