"""Command line interface for the CMT-Benchmark converter."""

import argparse
from pathlib import Path

from .adapter import CMTBenchmarkAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate CMT-Benchmark v2.1.0 tasks.")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--source-dir",
        type=Path,
        help="Read pinned data and scorer from a local snapshot.",
    )
    parser.add_argument("--split", choices=("full", "sanity", "parity"), default="full")
    parser.add_argument(
        "--task-ids",
        nargs="+",
        help="IDs, slugs or names, separated by spaces or commas.",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if args.task_ids:
        args.task_ids = [key.strip() for s in args.task_ids for key in s.split(",")]
    try:
        count = CMTBenchmarkAdapter(**vars(args)).run()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Generated {count} CMT-Benchmark tasks under {args.output_dir}")


if __name__ == "__main__":
    main()
