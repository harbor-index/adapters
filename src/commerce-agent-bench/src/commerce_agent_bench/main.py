"""CLI entrypoint for the Commerce Agent Bench Harbor adapter."""

from __future__ import annotations

import argparse
from pathlib import Path

from .adapter import CommerceAgentBenchAdapter

DEFAULT_OUTPUT_DIR = (
    Path(__file__).resolve().parents[4] / "datasets" / "commerce-agent-bench"
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for Commerce Agent Bench (v1.3.1)."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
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
    parser.add_argument(
        "--split",
        choices=["full", "text_only", "browser_textcapable", "vision"],
        default="full",
        help="Benchmark capability collection to generate (default: full = 107 tasks)",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Optional path to an existing local CommerceAgentBench checkout",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="Directory to cache the pinned upstream git clone",
    )
    args = parser.parse_args()

    adapter = CommerceAgentBenchAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        source_dir=args.source_dir,
        cache_dir=args.cache_dir,
    )
    adapter.run()


if __name__ == "__main__":
    main()
