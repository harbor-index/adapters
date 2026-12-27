"""Read-only preflight for an interrupted reproduction round."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .adapter import selected
from .budget import DB, BudgetStop


def check_result(folder):
    """Only skip an unambiguous, completed trial. A scored zero counts."""
    level = folder.name
    if folder.parent.name == "original":
        metrics = json.loads((folder / "result.json").read_bytes())
        if metrics["level"] != level:
            raise ValueError("Wrong native level")
    else:
        (trial,) = folder.glob("*/result.json")
        result = json.loads(trial.read_bytes())
        if (
            result["task_name"] != f"fudancvl/roboescape-{level}"
            or result["reward_valid"] is not True
            or result.get("exception_info")
        ):
            raise ValueError("Invalid Harbor trial")
        metrics = json.loads((trial.parent / "verifier/metrics.json").read_bytes())
        if result["verifier_result"]["rewards"]["reward"] != metrics["escape"]:
            raise ValueError("Inconsistent Harbor reward")
    if metrics["escape"] not in (0, 1) or not 0 <= metrics["progress"] <= 1:
        raise ValueError("Invalid metrics")


def missing_levels(out):
    if out.name not in {"original", "harbor"} or not out.is_dir() or out.is_symlink():
        raise ValueError("Expected an existing round and side")
    missing = []
    for row in selected("parity"):
        folder = out / row["id"]
        if folder.is_symlink():
            raise ValueError(f"Unexpected symlink at {folder}")
        if not folder.exists():
            missing.append(folder.name)
            continue
        try:
            check_result(folder)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise ValueError(
                f"Inspect and archive incomplete attempt at {folder}"
            ) from exc
    return missing


def check_ledger(db):
    # A typo in ROBOESCAPE_LEDGER must never create a fresh budget on resume.
    with closing(
        sqlite3.connect(db.resolve(strict=True).as_uri() + "?mode=ro", uri=True)
    ) as conn:
        if conn.execute("SELECT 1 FROM calls WHERE usage IS NULL LIMIT 1").fetchone():
            raise BudgetStop("Reconcile pending usage in the original ledger first")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    levels = missing_levels(args.out)
    if args.resume and levels:
        check_ledger(DB)
    for level in levels:
        print(level)
