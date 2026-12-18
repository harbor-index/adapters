import argparse
from pathlib import Path

from .adapter import HumanBehaviorBenchAdapter

DEFAULT_OUTPUT_DIR = Path("datasets/human-behavior-bench")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        type=Path,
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
    parser.add_argument("--split", choices=["public", "parity"], default="public")
    parser.add_argument("--normalize-reference", action="store_true",
                        help="Use unit-sum single-choice references in the experimental verifier")
    args = parser.parse_args()

    adapter = HumanBehaviorBenchAdapter(
        args.output_dir or (Path("datasets/public239-normalized-reference")
                            if args.normalize_reference else DEFAULT_OUTPUT_DIR),
        split=args.split,
        normalize_reference=args.normalize_reference,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
    )

    adapter.run()


if __name__ == "__main__":
    main()
