"""
Main entry point for the template adapter. Do not modify any of the existing flags.
You can add any additional flags you need.

Constructs the Adapter class defined in adapter.py and calls run() to generate tasks
in the Harbor format at the configured output directory.
"""

import argparse
from pathlib import Path

from .adapter import ClassEvalAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "classeval"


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
    parser.add_argument("--upstream-dir", type=Path, help="Pinned local ClassEval checkout (checksums verified)")
    parser.add_argument("--cache-dir", type=Path, help="Cache for checksum-verified upstream downloads")
    parser.add_argument("--split", choices=["verified", "full", "parity"], default="verified")
    args = parser.parse_args()

    adapter = ClassEvalAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        upstream_dir=args.upstream_dir,
        cache_dir=args.cache_dir,
        split=args.split,
    )

    names = adapter.run()
    print(f"Generated {len(names)} {args.split} tasks in {adapter.output_dir}")


if __name__ == "__main__":
    main()
