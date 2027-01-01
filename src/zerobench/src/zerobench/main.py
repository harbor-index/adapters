"""Generate ZeroBench tasks in Harbor format.

Usage: uv run zerobench --output-dir ../../datasets/zerobench
"""

import argparse
import logging
from pathlib import Path

from huggingface_hub.errors import GatedRepoError

from .adapter import DATASET, SPLITS, ZeroBenchAdapter

DATASETS_DIR = Path(__file__).resolve().parents[4] / "datasets"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Directory to write the tasks to (default: datasets/<split> in the repository)",
    )
    parser.add_argument("--limit", type=int, help="Generate only the first N tasks")
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace tasks that already exist"
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        metavar="ID",
        help="Generate only these tasks, e.g. 12 or zerobench__12",
    )
    parser.add_argument(
        "--split",
        choices=SPLITS,
        default="zerobench",
        help="The 100 main questions (default) or the 334 subquestions",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        help="Directory with a copy of the Hugging Face dataset, instead of downloading it",
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must not be negative")
    args.output_dir = args.output_dir or DATASETS_DIR / args.split

    logging.basicConfig(format="%(message)s")
    logging.getLogger(__package__).setLevel(logging.INFO)
    try:
        ZeroBenchAdapter(**vars(args)).run()
    except GatedRepoError:
        parser.exit(
            1,
            "ZeroBench is a gated dataset and this account has no access to it yet.\n"
            f"1. Log in and accept the terms at https://huggingface.co/datasets/{DATASET}\n"
            "2. Set HF_TOKEN to a token of that account, or run `hf auth login`\n",
        )


if __name__ == "__main__":
    main()
