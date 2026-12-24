"""
CLI entry point for the Explicit Edit Benchmark adapter.

Constructs the Adapter class defined in adapter.py and calls run() to generate tasks
in the Harbor format at the configured output directory.
"""

import argparse
import sys
from pathlib import Path

from .adapter import SPLITS, ExplicitEditAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "explicit-edit"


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
        "--split",
        choices=SPLITS,
        default="full",
        help="full: all upstream tasks (default). parity: the frozen parity subset in "
        "parity_tasks.json (22 tasks), checked against each fixture's sha256",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs (applied after --split)",
    )
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        default=None,
        help="Existing explicit-edit-benchmark checkout with node_modules installed "
        "(default: clone the pinned upstream commit into a temp dir). Must be at the "
        "pinned commit with no local changes.",
    )
    parser.add_argument(
        "--allow-unpinned-upstream",
        action="store_true",
        help="Allow an --upstream-dir that is not at the pinned commit or has local "
        "changes (prints a warning with the actual revision). For debugging only.",
    )
    args = parser.parse_args()

    adapter = ExplicitEditAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        upstream_dir=args.upstream_dir,
        allow_unpinned_upstream=args.allow_unpinned_upstream,
        split=args.split,
    )

    try:
        adapter.run()
    except (RuntimeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
