"""CLI entrypoint for the RealSWE -> Harbor adapter (ADP-CLI).

Examples:
    uv run realswe --output-dir datasets/realswe
    uv run realswe --output-dir datasets/realswe --split parity
    uv run realswe --output-dir datasets/realswe --task-ids astropy__astropy-13579 --overwrite
"""

from __future__ import annotations

import argparse
from pathlib import Path

from .adapter import RealSWEAdapter


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="realswe",
        description="Generate Harbor tasks from the RealSWE benchmark "
        "(gyuhyeong-k/RealSWE at a pinned commit).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets/realswe"),
        help="Directory to write generated tasks (default: datasets/realswe)",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these instance_ids (e.g. astropy__astropy-13579)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate only the first N tasks of the selection",
    )
    parser.add_argument(
        "--split",
        choices=["full", "verified", "pro", "parity"],
        default="full",
        help="full = all 381 tasks; verified = 121 SWE-bench Verified; "
        "pro = 260 SWE-bench Pro; parity = stratified 19-task subset (5.0%%)",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Existing pinned checkout of gyuhyeong-k/RealSWE",
    )
    parser.add_argument(
        "--parents-dir",
        type=Path,
        default=None,
        help="Directory holding pinned parent parquets "
        "(default: ~/.cache/harbor-realswe/parents, auto-downloaded if missing)",
    )
    parser.add_argument(
        "--pro-scripts-dir",
        type=Path,
        default=None,
        help="Existing SWE-bench_Pro-os run_scripts directory",
    )
    parser.add_argument(
        "--no-pro-scripts",
        action="store_true",
        help="Use offline language-aware fallback scripts instead of cloning "
        "scaleapi/SWE-bench_Pro-os for Pro tasks",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Regenerate tasks that already exist in --output-dir",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    adapter = RealSWEAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        source_dir=args.source_dir,
        split=args.split,
        parents_dir=args.parents_dir,
        pro_scripts_dir=args.pro_scripts_dir,
        use_pro_scripts=not args.no_pro_scripts,
    )
    adapter.run()


if __name__ == "__main__":
    main()
