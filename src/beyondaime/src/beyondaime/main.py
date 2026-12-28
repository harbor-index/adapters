import argparse
from pathlib import Path

from .adapter import BeyondAIMEAdapter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for BeyondAIME."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets/beyondaime"),
        help="Destination dataset directory (default: %(default)s)",
    )
    parser.add_argument(
        "--source", type=Path, help="Local copy of the pinned test.parquet"
    )
    parser.add_argument(
        "--task-ids", nargs="+", help="Task IDs such as beyondaime-001 beyondaime-010"
    )
    parser.add_argument(
        "--limit", type=int, help="Take the first N matching tasks in source order"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace selected task directories"
    )
    args = parser.parse_args()

    try:
        generated, skipped = BeyondAIMEAdapter(**vars(args)).run()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(
        f"Generated {generated} tasks, skipped {skipped} identical tasks in {args.output_dir}."
    )


if __name__ == "__main__":
    main()
