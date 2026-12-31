"""
Main entry point for the template adapter. Do not modify any of the existing flags.
You can add any additional flags you need.

Constructs the Adapter class defined in adapter.py and calls run() to generate tasks
in the Harbor format at the configured output directory.
"""

import argparse
from pathlib import Path

from .adapter import WildAGTEvalAdapter

# Default output dir: <repo>/datasets/<adapter_id> (the parity split gets its own,
# so it never shares a directory with the full dataset)
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "wildagteval"
DEFAULT_PARITY_OUTPUT_DIR = DEFAULT_OUTPUT_DIR.with_name("wildagteval-parity")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory to write generated tasks (default: datasets/wildagteval, or datasets/wildagteval-parity with --split parity)",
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
        "--split",
        choices=["full", "parity"],
        default="full",
        help="full: all 1,617 tasks; parity: the parity subset (see README)",
    )
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        default=None,
        help="Existing WildAGTEval checkout at the pinned commit (default: clone into --cache-dir)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="Where to clone upstream WildAGTEval (default: ~/.cache/harbor-wildagteval)",
    )
    args = parser.parse_args()

    output_dir = args.output_dir or (DEFAULT_PARITY_OUTPUT_DIR if args.split == "parity" else DEFAULT_OUTPUT_DIR)
    adapter = WildAGTEvalAdapter(
        output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        upstream_dir=args.upstream_dir,
        cache_dir=args.cache_dir,
    )

    adapter.run()


if __name__ == "__main__":
    main()
