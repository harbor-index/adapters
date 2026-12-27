"""Generate WhatWorkedBench tasks from the pinned upstream release."""

import argparse
from pathlib import Path

from .adapter import SUBSETS, WhatWorkedBenchAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Output directory (default: datasets/whatworkedbench, suffixed with -<split> for non-full splits)",
    )
    parser.add_argument(
        "--archive", type=Path, help="Pinned upstream tar.gz for offline generation"
    )
    parser.add_argument(
        "--task-ids", nargs="+", help="Upstream instances or registry slugs"
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--split", choices=["full", *SUBSETS], default="full")
    args = parser.parse_args()
    if args.output_dir is None:
        suffix = "" if args.split == "full" else f"-{args.split}"
        args.output_dir = Path("datasets") / f"whatworkedbench{suffix}"
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    try:
        WhatWorkedBenchAdapter(**vars(args)).run()
    except (FileExistsError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
