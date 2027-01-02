"""Generate JigShape tasks for Harbor."""

import argparse
from pathlib import Path

from .adapter import JigShapeAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument(
        "--source-dir",
        type=Path,
        help="Local HF snapshot containing split_index.json and validation/",
    )
    parser.add_argument("--limit", type=int, help="Cap the number of selected puzzles")
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace existing JigShape tasks"
    )
    parser.add_argument(
        "--task-ids", nargs="+", help="Source or directory IDs, e.g. g04-0001 g08-0001"
    )
    parser.add_argument(
        "--split", choices=("full", "validation", "parity"), default="full"
    )
    args = parser.parse_args()
    try:
        count = JigShapeAdapter(**vars(args)).run()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Generated {count} JigShape tasks in {args.output_dir}")


if __name__ == "__main__":
    main()
