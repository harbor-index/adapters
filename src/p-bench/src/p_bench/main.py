"""
Main entry point for the p-bench adapter. Do not modify the existing flags
(--output-dir, --limit, --overwrite, --task-ids); --split is this adapter's
addition, required by the agent guide for large benchmarks that run a
parity subset.

Constructs the Adapter class defined in adapter.py and calls run() to
generate tasks in the Harbor format at the configured output directory.
"""

import argparse
import sys
from pathlib import Path

from .adapter import PBenchAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "p-bench"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks for P-Bench")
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
        help="Generate only the first N tasks (after --split/--task-ids filtering, sorted by upstream task_id)",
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
        help="Only generate these task IDs (accepts upstream task_id, sanitized folder name, or full Harbor registry name)",
    )
    parser.add_argument(
        "--split",
        choices=["full", "easy", "hard", "parity"],
        default="hard",
        help=(
            "Which subset to generate: hard (222 tasks, default -- the "
            "officially adapted/registered scope; P-Easy is excluded per "
            "organizer guidance, ~70%% saturated), full (all 425, local "
            "experimentation only), easy (203, local experimentation only), "
            "or parity (22-task stratified subset of Hard, seed 42)"
        ),
    )
    args = parser.parse_args()

    adapter = PBenchAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
    )

    try:
        result = adapter.run()
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    print(
        f"p-bench: selected={result['selected']} generated={result['generated']} "
        f"skipped={result['skipped']} -> {args.output_dir}"
    )


if __name__ == "__main__":
    main()
