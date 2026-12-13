"""Summarize paired BBEH-Mini run files. No agents or network calls.

python compare.py original/ harbor/ --ids bbeh-mini-0001 bbeh-mini-0002 ...
Alternatively, use --manifest ids.json with a JSON array of task IDs.
Use the same three filenames in both directories, one JSON object per run.
Values must be binary grades from the respective evaluators. Units are fractions.
"""

import argparse
import json
import math
import re
from pathlib import Path
from statistics import mean, stdev


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate task key")
    return result


def load_runs(directory, ids):
    paths = sorted(directory.glob("*.json"))
    if len(paths) != 3:
        raise ValueError(f"{directory} must contain exactly three JSON files")
    runs = {}
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        if not isinstance(data, dict) or set(data) != set(ids):
            raise ValueError(f"{path} must have exactly the expected task IDs")
        for task, score in data.items():
            if type(score) not in (int, float) or score not in (0, 1):
                raise ValueError(f"{path}: nonbinary grade for {task}")
        runs[path.name] = data
    return runs


def summarize(original, harbor, ids):
    if not isinstance(ids, list) or not ids or any(
        not isinstance(t, str) or not re.fullmatch(r"bbeh-mini-[0-9]{4}", t) for t in ids
    ):
        raise ValueError("expected a nonempty list of bbeh-mini-NNNN task IDs")
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate task ID in manifest")
    left, right = load_runs(original, ids), load_runs(harbor, ids)
    if left.keys() != right.keys():
        raise ValueError("pair runs by identical filenames in original and harbor")
    names = sorted(left)
    a, b = ([mean(side[n].values()) for n in names] for side in (left, right))
    discordance = {t: [n for n in names if left[n][t] != right[n][t]] for t in ids}
    return {
        "metric": "micro_accuracy",
        "tasks_per_run": len(ids),
        "run_order": names,
        "original_runs": a,
        "harbor_runs": b,
        "original": {"mean": mean(a), "sample_sem": stdev(a) / math.sqrt(len(a))},
        "harbor": {"mean": mean(b), "sample_sem": stdev(b) / math.sqrt(len(b))},
        "ranges_overlap": max(min(a), min(b)) <= min(max(a), max(b)),
        "paired_run_mse": mean((x - y) ** 2 for x, y in zip(a, b)),
        "discordant_runs_by_task": discordance,
        "discordance_rate": sum(map(len, discordance.values())) / (len(ids) * len(names)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("original", type=Path)
    parser.add_argument("harbor", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--ids", nargs="+")
    group.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    try:
        if args.original.samefile(args.harbor):
            parser.error("provide separate original and harbor directories")
        ids = args.ids if args.ids else json.loads(args.manifest.read_text(encoding="utf-8"))
        print(json.dumps(summarize(args.original, args.harbor, ids), indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
