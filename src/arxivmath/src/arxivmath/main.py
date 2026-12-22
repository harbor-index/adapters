"""Command-line entry point for the MathArena arXivMath Harbor adapter."""

from __future__ import annotations

import argparse
from pathlib import Path

from arxivmath.adapter import ArxivMathAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets/arxivmath"),
        help="Destination directory for generated Harbor tasks (default: datasets/arxivmath)",
    )
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        help="Optional local clone of eth-sri/matharena at the pinned commit",
    )
    parser.add_argument(
        "--dataset-file",
        type=Path,
        help="Optional local copy of the pinned MathArena/arxivmath parquet file",
    )
    parser.add_argument(
        "--split",
        choices=("full", "parity"),
        default="full",
        help="Task split to generate: 'full' (103 tasks) or 'parity' (40 stratified tasks)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Maximum number of tasks to generate",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing task directories created by this adapter",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        help="Specific task IDs to generate (e.g. arxivmath-december-01)",
    )
    args = parser.parse_args()

    try:
        adapter = ArxivMathAdapter(
            args.output_dir,
            upstream_dir=args.upstream_dir,
            dataset_file=args.dataset_file,
        )
        generated, skipped = adapter.run(
            split=args.split,
            task_ids=args.task_ids,
            limit=args.limit,
            overwrite=args.overwrite,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    print(f"arXivMath: {generated} generated, {skipped} skipped")


if __name__ == "__main__":
    main()
