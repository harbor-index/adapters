"""Score an upstream ``algoworlds evaluate`` subset run with ``score_decision``.

    python parity/score_original.py results/original-run1 [more run dirs...]

Run it with the Python environment that has upstream installed (the one
``run_original.sh`` uses). Writes
``parity-score.json`` into each run directory and prints one line per run.
A run with infrastructure errors is reported as blocked, one with selected
worlds missing (upstream crashed) as incomplete, and one with more than one
result file for a world, or a result for a world it did not select, as
invalid; none of these is a valid score.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from algoworlds import score_decision


def score_run(run_dir: Path) -> dict:
    worlds = sorted((run_dir / "worlds").glob("*.json"))
    # A crash (rather than upstream's own "blocked") leaves selected worlds
    # without a result file; count those as missing, not as scored.
    expected = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))["algorithmic_world_ids"]
    per_world, blocked = {}, []
    found = [json.loads(p.read_text(encoding="utf-8"))["algorithmic_world_id"] for p in worlds]
    missing = sorted(set(expected) - set(found))
    # Coverage alone would let a second result file for one world silently
    # replace the first, so repeated and unselected worlds invalidate the run.
    duplicates = sorted({w for w in found if found.count(w) > 1})
    unexpected = sorted(set(found) - set(expected))
    for path in worlds:
        result = json.loads(path.read_text(encoding="utf-8"))
        world_id = result["algorithmic_world_id"]
        if result.get("status") != "completed":
            blocked.append(world_id)
            continue
        decision = result.get("final_decision")
        per_world[world_id] = {
            "exact_optimality": score_decision(world_id, decision) if decision is not None else 0,
            "submitted": decision is not None,
            "termination": result.get("termination"),
            "turns": result.get("turns"),
            "tool_calls": len(result.get("tool_calls") or []),
        }
    solved = sum(w["exact_optimality"] for w in per_world.values())
    summary = {
        "run_dir": str(run_dir),
        "status": (
            "invalid" if duplicates or unexpected else "incomplete" if missing else "blocked" if blocked else "completed"
        ),
        "world_count": len(expected),
        "missing_worlds": missing,
        "duplicate_worlds": duplicates,
        "unexpected_worlds": unexpected,
        "infrastructure_errors": blocked,
        "exact_optimal_count": solved,
        "exact_optimality_percent": round(100 * solved / len(per_world), 4) if per_world else None,
        "worlds": per_world,
    }
    (run_dir / "parity-score.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        s = score_run(Path(arg).resolve())
        print(f"{arg}: {s['status']} {s['exact_optimal_count']}/{s['world_count']} "
              f"= {s['exact_optimality_percent']}%"
              + (f" ({len(s['infrastructure_errors'])} infrastructure errors)" if s["infrastructure_errors"] else "")
              + (f" ({len(s['missing_worlds'])} worlds without a result: upstream crashed)" if s["missing_worlds"] else "")
              + (f" (more than one result for: {', '.join(s['duplicate_worlds'])})" if s["duplicate_worlds"] else "")
              + (f" (results for unselected worlds: {', '.join(s['unexpected_worlds'])})" if s["unexpected_worlds"] else ""))
