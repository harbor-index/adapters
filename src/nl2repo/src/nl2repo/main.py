#!/usr/bin/env python3
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from nl2repo.adapter import NL2RepoAdapter, UPSTREAM_COMMIT
else:
    from .adapter import NL2RepoAdapter, UPSTREAM_COMMIT

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

DEFAULT_OUTPUT_DIR = Path("datasets/nl2repo")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for NL2Repo-Bench."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory for generated task folders.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate at most this many tasks.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace task directories that already exist.",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these upstream project names.",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="full is the adapted tasks; parity is 7 of those tasks (about 10%).",
    )
    parser.add_argument(
        "--commit",
        default=UPSTREAM_COMMIT,
        help="Pinned NL2RepoBench commit to read task specs from.",
    )
    args = parser.parse_args()

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    adapter = NL2RepoAdapter(
        output_dir=output_dir,
        overwrite=args.overwrite,
        commit=args.commit,
    )
    generated = adapter.run(args.task_ids, limit=args.limit, split=args.split)
    logger.info("Generated %s task(s) in %s", generated, output_dir)
    return 0 if generated else 1


if __name__ == "__main__":
    raise SystemExit(main())
