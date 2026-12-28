import argparse
from pathlib import Path

from .adapter import AdsBenchAdapter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate offline AdsBench v1.3 Harbor tasks."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets/adsbench"),
        help="Destination dataset directory (default: %(default)s)",
    )
    parser.add_argument(
        "--source-dir", type=Path, help="Local checkout of the pinned AdsBench release"
    )
    parser.add_argument(
        "--task-ids", nargs="+", help="Task IDs such as adsbench-t01 adsbench-t25"
    )
    parser.add_argument(
        "--limit", type=int, help="Take the first N matching tasks in source order"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace selected task directories"
    )

    try:
        generated, skipped = AdsBenchAdapter(**vars(parser.parse_args())).run()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Generated {generated} tasks, skipped {skipped} identical tasks.")


if __name__ == "__main__":
    main()
