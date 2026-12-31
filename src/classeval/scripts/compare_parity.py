"""Compare six complete run score sets; do not manufacture parity evidence.

Original inputs are saved-prediction score summaries. Harbor inputs are
completed job directories. This script compares scores but cannot establish
that original generation was independent or that agent settings matched.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import statistics

from classeval.adapter import PARITY_IDS
from classeval.parity import scored_agent_exception


def score_set(records):
    scores = {}
    for record in records:
        task = record["task_id"]
        value = record["reward"]
        if task in scores or type(value) not in (int, float) or value not in (0, 1):
            raise ValueError(f"Duplicate or non-binary reward: {task}")
        scores[task] = int(value)
    if set(scores) != PARITY_IDS:
        raise ValueError(f"Incomplete parity run: missing={sorted(PARITY_IDS-set(scores))}, "
                         f"unexpected={sorted(set(scores)-PARITY_IDS)}")
    return sum(scores.values()) / len(scores)


def original_scores(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("backend") != "docker" or data.get("generation_artifacts_verified") is not True:
        raise ValueError(f"Original score summary lacks verified independent artifact hashes and Docker scoring: {path}")
    return score_set(data["results"])


def harbor_scores(directory):
    results = []
    for path in sorted(directory.glob("*/result.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        agent_exception = scored_agent_exception(data)
        if (data.get("reward_valid") is False or not data.get("verifier_result")
                or (agent_exception is not None and data.get("reward_valid") is not True)):
            raise ValueError(f"Harbor trial failed to produce a valid reward: {path.parent.name}")
        task = data["task_name"].rsplit("/", 1)[-1]
        if not task.startswith("classeval-"):
            raise ValueError(f"Unexpected Harbor task: {task}")
        results.append({"task_id": f"ClassEval_{task.split('-')[-1]}",
                        "reward": data["verifier_result"]["rewards"]["reward"]})
    return score_set(results)


def compare(original, harbor):
    result = {
        "kind": "score-comparison-only",
        "original_runs": original,
        "harbor_runs": harbor,
        "original_mean": statistics.mean(original),
        "harbor_mean": statistics.mean(harbor),
        "original_sample_sem": statistics.stdev(original) / math.sqrt(len(original)),
        "harbor_sample_sem": statistics.stdev(harbor) / math.sqrt(len(harbor)),
        "paired_run_mse": statistics.mean((a-b)**2 for a,b in zip(original, harbor, strict=True)),
        "run_ranges_overlap": max(min(original), min(harbor)) <= min(max(original), max(harbor)),
        "formal_parity_verified": False,
        "reason": "Independent original generation, pinned identical agent/model/settings, and maintainer approval require separate evidence.",
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", nargs=3, type=Path, required=True,
                        help="Three original score summaries, in run order")
    parser.add_argument("--harbor", nargs=3, type=Path, required=True,
                        help="Three completed Harbor job directories, in matching run order")
    args = parser.parse_args()
    if len(set(p.resolve() for p in args.original)) != 3 or len(set(p.resolve() for p in args.harbor)) != 3:
        parser.error("Each repeat must have a distinct result path")
    print(json.dumps(compare([original_scores(p) for p in args.original],
                             [harbor_scores(p) for p in args.harbor]), indent=2))


if __name__ == "__main__":
    main()
