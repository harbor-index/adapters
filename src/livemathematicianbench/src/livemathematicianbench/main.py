import argparse
from pathlib import Path

from .adapter import DEFAULT, SPLITS, LiveMathematicianBenchAdapter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate LiveMathematicianBench v7 hard tasks."
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--data-dir",
        type=Path,
        help="Offline directory containing hard-202606.json",
    )
    parser.add_argument(
        "--split",
        choices=SPLITS,
        default=DEFAULT,
        help="Default: 202606. Sanity and parity are disjoint June subsets.",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--task-ids",
        nargs="+",
        help="Source IDs, generated names or directory slugs (space or comma separated)",
    )
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if args.task_ids:
        args.task_ids = [
            part.strip() for word in args.task_ids for part in word.split(",")
        ]
    try:
        LiveMathematicianBenchAdapter(**vars(args)).run()
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
