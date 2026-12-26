"""CLI entry point: generate Harbor tasks for VLoc Bench (Phase A).

uv run vloc-bench --output-dir datasets/vloc-bench
"""

import argparse
from pathlib import Path

from .adapter import VLocBenchAdapter

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "vloc-bench"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for VLoc Bench (Phase A, 497 of 500 entries)."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write generated tasks",
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Generate only the first N tasks"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Overwrite existing tasks"
    )
    parser.add_argument(
        "--task-ids", nargs="+", default=None, help="Only these entries (alpha_id)"
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="'parity' generates the deterministic ecosystem-stratified parity subset (25 entries)",
    )
    parser.add_argument(
        "--benchmark-dir",
        type=Path,
        default=None,
        help="Local checkout of the benchmark at the pinned commit (default: cloned into ~/.cache)",
    )
    parser.add_argument(
        "--allow-unpinned",
        action="store_true",
        help="Allow a --benchmark-dir that is not the clean pinned commit (not for published datasets)",
    )
    args = parser.parse_args()

    VLocBenchAdapter(
        args.output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        benchmark_dir=args.benchmark_dir,
        split=args.split,
        allow_unpinned=args.allow_unpinned,
    ).run()


if __name__ == "__main__":
    main()
