import argparse
import logging
import sys
from pathlib import Path

from hardsecbench.adapter import HardSecBenchAdapter

logger = logging.getLogger(__name__)


def non_negative_int(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must not be negative")
    return number


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks from HardSecBench (pinned upstream release)."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets") / "hardsecbench",
        help="Where to write task directories (default: datasets/hardsecbench)",
    )
    parser.add_argument(
        "--limit", type=non_negative_int, default=None, help="Generate at most N tasks"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace existing task directories"
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only these task ids (e.g. cwe-1209-seed0)",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="full: all adapted tasks; parity: seeded 92-task subset (60 Verilog, 32 C)",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Existing HardSecBench checkout (default: clone the pinned commit into the cache)",
    )
    parser.add_argument(
        "--cache-dir", type=Path, default=None, help="Cache for the clone and data"
    )
    parser.add_argument(
        "--include-excluded",
        action="store_true",
        help="Also generate the tasks excluded for broken upstream references (for checking)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        HardSecBenchAdapter(
            output_dir=args.output_dir,
            source_dir=args.source_dir,
            cache_dir=args.cache_dir,
            task_ids=args.task_ids,
            limit=args.limit,
            overwrite=args.overwrite,
            split=args.split,
            include_excluded=args.include_excluded,
        ).run()
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        logger.error("%s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
