"""
Main entry point for the template adapter. Do not modify any of the existing flags.
You can add any additional flags you need.

Constructs the Adapter class defined in adapter.py and calls run() to generate tasks
in the Harbor format at the configured output directory.
"""

import argparse
from pathlib import Path

from .adapter import DATASET_NAMES, SIZES, SPLITS, PersonaMemV2Adapter, default_cache_dir

# Default output dir: <repo>/datasets/<dataset name>, one dataset per history size
DATASETS_DIR = Path(__file__).resolve().parents[4] / "datasets"


def default_output_dir(size: str) -> Path:
    return DATASETS_DIR / DATASET_NAMES[size]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory to write generated tasks "
        "(default: datasets/personamem-v2, or datasets/personamem-v2-128k with --size 128k)",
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
        help="Only generate these task IDs (e.g. persona-521-q3; persona-521 selects all of a persona's queries)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=default_cache_dir(),
        help="Where downloaded HF files are cached (default: %(default)s)",
    )
    parser.add_argument(
        "--split",
        choices=SPLITS,
        default="full",
        help="full: all 5,000 queries; parity: the fixed 250-query parity subset",
    )
    parser.add_argument(
        "--size",
        choices=SIZES,
        default="32k",
        help="Chat history size: upstream's 32k or 128k histories (default: %(default)s)",
    )
    parser.add_argument(
        "--option-seed",
        type=int,
        default=0,
        help="Option-order seed. 0 (default) is the fixed md5 order of the published "
        "dataset; another value gives another reproducible order, e.g. one per parity run",
    )
    args = parser.parse_args()

    adapter = PersonaMemV2Adapter(
        args.output_dir or default_output_dir(args.size),
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        cache_dir=args.cache_dir,
        split=args.split,
        size=args.size,
        option_seed=args.option_seed,
    )

    adapter.run()


if __name__ == "__main__":
    main()
