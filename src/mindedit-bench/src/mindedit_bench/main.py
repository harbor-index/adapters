"""Generate MindEdit-Bench tasks for Harbor."""

import argparse
from pathlib import Path

from .adapter import MindEditBenchAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument(
        "--source-dir", type=Path, help="Local HF snapshot containing data/*.parquet"
    )
    parser.add_argument(
        "--limit", type=int, help="Cap the number of selected questions"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace existing MindEdit tasks"
    )
    parser.add_argument(
        "--task-ids", nargs="+", help="Source or directory IDs, e.g. L1_0001 l3a-0002"
    )
    parser.add_argument("--split", choices=("full", "parity"), default="full")
    args = parser.parse_args()
    try:
        count = MindEditBenchAdapter(**vars(args)).run()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Generated {count} MindEdit-Bench tasks in {args.output_dir}")


if __name__ == "__main__":
    main()
