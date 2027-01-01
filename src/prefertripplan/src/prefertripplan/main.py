"""Command-line entry point: generate Harbor tasks for PreferTripPlan."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .adapter import PreferTripPlanAdapter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for PreferTripPlan"
    )
    parser.add_argument(
        "--output-dir", type=Path, default=Path("datasets/prefertripplan")
    )
    parser.add_argument(
        "--limit", type=int, help="generate only the first N selected tasks"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="regenerate tasks that already exist"
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        help="row ids or task names, e.g. 12 or prefertripplan-012",
    )
    parser.add_argument(
        "--split",
        choices=["test", "parity"],
        default="test",
        help="test: the 225-row benchmark split; parity: the fixed sample used for parity runs",
    )
    parser.add_argument(
        "--include-infeasible",
        action="store_true",
        help="also generate the rows that no plan can pass under the official evaluator",
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        PreferTripPlanAdapter(**vars(args)).run()
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
