"""Command-line entry point for LongRCA Bench."""

import argparse
from pathlib import Path

from .adapter import LongRCABenchAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Dedicated task directory, e.g. datasets/longrca-bench-parity for --split parity",
    )
    parser.add_argument("--split", choices=["full", "mini", "parity"], default="full")
    parser.add_argument(
        "--parquet", type=Path, help="Local pinned full or mini Parquet file"
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--task-ids", nargs="+", help="Original IDs or generated directory names"
    )
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    try:
        LongRCABenchAdapter(**vars(args)).run()
    except (FileExistsError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
