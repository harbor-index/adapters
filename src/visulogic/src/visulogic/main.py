"""Generate VisuLogic tasks in Harbor format.

Usage: uv run visulogic --output-dir ../../datasets/visulogic
"""

import argparse
import logging
from pathlib import Path

from .adapter import VisuLogicAdapter

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "visulogic"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write the tasks to (default: datasets/visulogic in the repository)",
    )
    parser.add_argument("--limit", type=int, help="Generate only the first N tasks")
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace tasks that already exist"
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        metavar="ID",
        help="Generate only these tasks, e.g. 00012 or visulogic__00012",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        help="Directory with data.jsonl and images.zip, instead of downloading them",
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must not be negative")

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    VisuLogicAdapter(**vars(args)).run()


if __name__ == "__main__":
    main()
