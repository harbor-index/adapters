"""Generate Harbor tasks for Multi-Challenge."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .adapter import MultiChallengeAdapter

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)


def _default_output_dir() -> Path:
    return Path("datasets") / "multi-challenge"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for the Multi-Challenge benchmark",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=_default_output_dir(),
        help="Directory to write generated tasks (default: datasets/multi-challenge)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate only the first N tasks after split and id filters",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing task directories",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these question ids or task directory names",
    )
    parser.add_argument(
        "--split",
        choices=("full", "parity"),
        default="full",
        help="full writes every task; parity writes the fixed 10%% stratified subset",
    )
    parser.add_argument(
        "--data-file",
        type=Path,
        default=None,
        help="Local benchmark_questions.jsonl. Defaults to the pinned upstream file.",
    )
    parser.add_argument(
        "--responses-dir",
        type=Path,
        default=None,
        help="Local data/final_model_responses directory. Defaults to the pinned files.",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    output_dir: Path = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Output directory: %s", output_dir.resolve())
    adapter = MultiChallengeAdapter(
        output_dir=output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        split=args.split,
        data_file=args.data_file,
        responses_dir=args.responses_dir,
    )
    logger.info("Loaded %s conversations", len(adapter.records))
    adapter.run()
    logger.info("Generated tasks in %s", output_dir)


if __name__ == "__main__":
    main()
