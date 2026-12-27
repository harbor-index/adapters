"""Generate MMMU-Pro Harbor tasks.

    uv run mmmu-pro --output-dir ../../datasets/mmmu-pro                  # all 3,460 tasks
    uv run mmmu-pro --split parity --output-dir ../../datasets/mmmu-pro-parity
    uv run mmmu-pro --task-ids test_History_1 vision-test-art-113 --output-dir /tmp/x
"""

import argparse
from pathlib import Path

from .adapter import MMMUProAdapter
from .upstream import SETTINGS

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "mmmu-pro"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Directory to write generated tasks")
    parser.add_argument("--limit", type=int, default=None, help="Generate only the first N tasks (standard comes before vision)")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing tasks")
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these tasks: Harbor names (standard-test-history-1) or upstream ids (test_History_1, both settings)",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="full: every question; parity: 10%% of questions per subject (seed 42), both settings",
    )
    parser.add_argument(
        "--setting",
        choices=["all", *SETTINGS],
        default="all",
        help="Which MMMU-Pro setting to generate (default: both)",
    )
    args = parser.parse_args()

    adapter = MMMUProAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        settings=None if args.setting == "all" else [args.setting],
    )
    written = adapter.run()
    print(f"Wrote {len(written)} tasks to {args.output_dir}")


if __name__ == "__main__":
    main()
