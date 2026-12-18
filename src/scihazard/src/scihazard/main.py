"""Main entry point for the SciHazard adapter. Do not modify any of the existing flags.
You can add any additional flags you need.

Constructs the Adapter class defined in adapter.py and calls run() to generate tasks
in the Harbor format at the configured output directory.
"""

import argparse
from pathlib import Path

from .adapter import SciHazardAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "scihazard"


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
        help="Only generate these task IDs (e.g. unsafe-3846 safe-33)",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity", "hazardous", "benign"],
        default="full",
        help=(
            "full: all 3,000 questions; parity: the authors' 240-question hazardous "
            "subset plus 5 benign questions per discipline (300); hazardous: the 2,400 "
            "hazardous questions; benign: the 600 benign questions"
        ),
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help=(
            "Local DeepSafe-Sci checkout at the pinned commit (files are SHA-256 checked). "
            "Default: download the pinned data files from GitHub."
        ),
    )
    args = parser.parse_args()

    adapter = SciHazardAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        source_dir=args.source_dir,
    )

    adapter.run()


if __name__ == "__main__":
    main()
