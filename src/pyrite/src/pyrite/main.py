"""Generate Pyrite tasks."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pyrite.adapter import PyriteAdapter
else:
    from .adapter import PyriteAdapter

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks for Pyrite")
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/pyrite"))
    parser.add_argument("--limit", "--num-tasks", type=int, dest="limit", default=None)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--task-ids", nargs="+", default=None)
    parser.add_argument(
        "--split",
        choices=["full", "parity", "curated", "random"],
        default="full",
        help="full=1,500 tasks; parity=pre-registered 150-task cohort",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Local directory with the two pinned upstream CSVs "
        "(default: download from the pinned upstream commit)",
    )
    args = parser.parse_args()
    adapter = PyriteAdapter(
        output_dir=args.output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        split=args.split,
        data_dir=args.data_dir,
    )
    adapter.run()


if __name__ == "__main__":
    main()
