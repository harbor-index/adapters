"""Generate MaritimeBench tasks in Harbor format.

uv run maritimebench --output-dir ../../datasets/maritimebench
"""

import argparse
import logging
from pathlib import Path

from .adapter import MaritimeBenchAdapter

logger = logging.getLogger(__name__)

# Default output dir: <repo>/datasets/maritimebench
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "maritimebench"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write tasks to",
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Generate only the first N tasks"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Overwrite existing tasks"
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task ids (e.g. 7, 0007 or maritimebench__0007)",
    )
    parser.add_argument(
        "--data-file",
        type=Path,
        default=None,
        help="A local copy of MaritimeBench.jsonl instead of downloading the pinned revision",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="full: all 1,888 questions; parity: the 500 questions OpenCompass "
        "samples with test_range=500 (seeded with random.Random(500))",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must be zero or positive")

    MaritimeBenchAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        data_file=args.data_file,
        split=args.split,
    ).run()


if __name__ == "__main__":
    main()
