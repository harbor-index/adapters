"""Command-line entry point for the PhySciBench dataset generator."""

import argparse
from pathlib import Path

from .adapter import PhySciBenchAdapter

PROJECT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_DIR = PROJECT_DIR / "datasets" / "physcibench"
DEFAULT_DATA_DIR = PROJECT_DIR / "source-data" / "PhySciBench"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR,
                        help="Directory containing physcibench.json and files/")
    parser.add_argument("--limit", type=int, help="Generate at most N selected tasks")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing selected tasks")
    parser.add_argument("--task-ids", nargs="+", help="Generate only these upstream IDs")
    parser.add_argument("--split", choices=("release", "parity", "audit"), default="release",
                        help="Release tasks, fixed parity sample, or all non-code tasks for audit")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if args.split == "parity" and (args.limit is not None or args.task_ids is not None):
        parser.error("--split parity cannot be combined with --limit or --task-ids")
    if args.split != "release" and args.output_dir == DEFAULT_OUTPUT_DIR:
        parser.error("Provide a separate --output-dir for parity or audit generation")
    adapter = PhySciBenchAdapter(
        args.output_dir,
        args.data_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
    )
    try:
        adapter.run()
    except (OSError, ValueError) as exc:
        parser.exit(1, f"physcibench: {exc}\n")


if __name__ == "__main__":
    main()
