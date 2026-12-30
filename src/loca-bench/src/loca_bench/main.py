"""
Main entry point for the template adapter. Do not modify any of the existing flags.
You can add any additional flags you need.

Constructs the Adapter class defined in adapter.py and calls run() to generate tasks
in the Harbor format at the configured output directory.
"""

import argparse
from pathlib import Path

from .adapter import CONTEXT_SIZES, LOCABenchAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "loca-bench"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write generated tasks",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate only the first N tasks",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing tasks",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs",
    )
    parser.add_argument(
        "--context-size",
        choices=CONTEXT_SIZES,
        default="256k",
        help="LOCA-bench environment description length",
    )
    parser.add_argument(
        "--split",
        choices=("full", "parity"),
        default="full",
        help="Generate all 75 tasks or the 8-task parity subset",
    )
    parser.add_argument(
        "--repo-dir",
        type=Path,
        default=None,
        help="Existing LOCA-bench checkout (cloned to a cache directory if omitted)",
    )
    args = parser.parse_args()

    adapter = LOCABenchAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        context_size=args.context_size,
        repo_dir=args.repo_dir,
        split=args.split,
    )

    paths = adapter.run()
    print(f"Wrote {len(paths)} tasks to {args.output_dir}")


if __name__ == "__main__":
    main()
