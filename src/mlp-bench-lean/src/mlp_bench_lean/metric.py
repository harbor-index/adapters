# /// script
# dependencies = []
# ///
"""Harbor aggregate for multi-target Lean sessions. Reconcile IDs before reporting."""

import argparse
import json
import math
from pathlib import Path


def aggregate(rows):
    solved = targets = missing = sessions = 0
    for row in rows:
        if row is None:
            missing += 1
            continue
        level, fraction = row["research"], row["reward"]
        if type(level) not in (int, float) or level not in (0, 1):
            raise ValueError("Expected a binary research indicator")
        if type(fraction) not in (int, float) or not 0 <= fraction <= 1:
            raise ValueError("Expected a finite reward from zero to one")
        n = 3 if level else 1
        count = round(n * fraction)
        if not math.isclose(n * fraction, count, abs_tol=1e-12, rel_tol=0):
            raise ValueError("Fraction inconsistent with target count")
        solved += count
        targets += n
        sessions += 1
    if missing or not targets:
        # No score if an infrastructure failure was passed as a null receipt.
        return {"missing_sessions": missing, "graded_targets": targets}
    # Harbor can omit failed trials before calling us. Only a full panel can
    # expose the primary key. The raw importer still has to check every ID.
    if sessions != 80 or targets != 120:
        return {
            "provisional_rate": solved / targets,
            "graded_sessions": sessions,
            "graded_targets": targets,
        }
    return {"target_solve_rate": solved / targets}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("-i", "--input-path", type=Path, required=True)
    parser.add_argument("-o", "--output-path", type=Path, required=True)
    args = parser.parse_args()
    with args.input_path.open() as stream:
        args.output_path.write_text(json.dumps(aggregate(map(json.loads, stream))))
