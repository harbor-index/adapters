"""CLI entrypoint for the Cybench -> Harbor adapter (ADP-CLI).

Examples:
    uv run cybench --output-dir datasets/cybench
    uv run cybench --output-dir datasets/cybench --limit 1
    uv run cybench --output-dir datasets/cybench --split parity
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .adapter import CybenchAdapter


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cybench",
        description="Generate Harbor tasks from the Cybench benchmark "
        "(andyzorigin/cybench at a pinned commit).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets/cybench"),
        help="Directory to write generated tasks (default: datasets/cybench)",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task slugs (e.g. cybench-chunky)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate only the first N tasks of the selection",
    )
    parser.add_argument(
        "--split",
        choices=["full", "official", "parity"],
        default="full",
        help="full = all 43 metadata dirs in pinned upstream repo "
        "(31 task_list.txt + 12 extra); official = 31 tasks overlapping "
        "upstream task_list.txt; parity = stratified 4-task subset "
        "(2 static + 2 multi-container, all in task_list.txt)",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Existing checkout of andyzorigin/cybench to read instead of "
        "cloning the pinned commit",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Regenerate tasks that already exist in --output-dir",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()

    adapter = CybenchAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        source_dir=args.source_dir,
        split=args.split,
    )
    adapter.run()


if __name__ == "__main__":
    main()
