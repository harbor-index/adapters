"""Command line entry point: ``uv run longmemeval`` writes one task per question."""

import argparse
import logging
from pathlib import Path

from .adapter import DEFAULT_CACHE_DIR, SPLITS, VARIANTS, LongMemEvalAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "longmemeval"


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
        "--variant",
        choices=sorted(VARIANTS),
        default="s",
        help="Benchmark variant (only LongMemEval_S for now)",
    )
    parser.add_argument(
        "--split",
        choices=SPLITS,
        default="full",
        help="'parity': the fixed 25-question stratified subset (5%%); 'sanity': "
        "the top-ranked question of each (question type, abstention) group of "
        "the parity subset (7)",
    )
    parser.add_argument(
        "--data-file",
        type=Path,
        default=None,
        help="Use a local copy of the dataset JSON instead of downloading it "
        "(its sha256 must match the pinned revision)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help="Where the downloaded dataset is kept",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    adapter = LongMemEvalAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        variant=args.variant,
        split=args.split,
        data_file=args.data_file,
        cache_dir=args.cache_dir,
    )

    adapter.run()


if __name__ == "__main__":
    main()
