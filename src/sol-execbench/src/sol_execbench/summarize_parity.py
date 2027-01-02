"""Summarize private binary outcome manifests without exposing individual task IDs."""

import argparse
import json
import math
import statistics
from pathlib import Path


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate field or task")
        result[key] = value
    return result


def summarize(manifest):
    expected = manifest["tasks"]
    if (
        not isinstance(expected, list)
        or not expected
        or not all(isinstance(t, str) and t.strip() for t in expected)
        or len(set(expected)) != len(expected)
    ):
        raise ValueError("Expected a nonempty list of unique task keys")
    sides = ("original", "harbor")
    rounds = manifest["rounds"]
    if not isinstance(rounds, list) or len(rounds) < 2:
        raise ValueError("At least two paired rounds are required")
    results = {side: [] for side in sides}
    disagreements = []
    for pair in rounds:
        if set(pair) != set(sides):
            raise ValueError("Each round requires both sides")
        for side in sides:
            run = pair[side]
            if not isinstance(run, dict) or set(run) != set(expected):
                raise ValueError("Task selection differs from the agreed manifest")
            if any(type(x) is not int or x not in (0, 1) for x in run.values()):
                raise ValueError(
                    "Unresolved trial or nonbinary outcome. Investigate before scoring."
                )
            results[side].append(100 * sum(run.values()) / len(expected))
        disagreements.append(
            {
                side + "_only": sum(
                    pair[side][t] == 1 and pair[other][t] == 0 for t in expected
                )
                for side, other in (sides, sides[::-1])
            }
        )

    def stats(values):
        return {
            "pass_rates_pct": values,
            "mean_pct": statistics.mean(values),
            "sample_sem_pp": statistics.stdev(values) / math.sqrt(len(values)),
        }

    a, b = results.values()
    return {
        "task_count": len(expected),
        "round_count": len(rounds),
        **{side: stats(results[side]) for side in sides},
        "one_sided_passes_by_round": disagreements,
        "run_ranges_overlap": max(a) >= min(b) and max(b) >= min(a),
    }


if __name__ == "__main__":
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("manifest", type=Path)
    args = arg.parse_args()
    try:
        report = summarize(
            json.loads(args.manifest.read_text(), object_pairs_hook=unique)
        )
    except (OSError, ValueError, KeyError, TypeError) as exc:
        arg.error(f"Invalid or incomplete private manifest ({type(exc).__name__})")
    print(json.dumps(report, indent=2))
