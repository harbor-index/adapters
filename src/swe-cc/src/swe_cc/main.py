"""Canonical CLI entry point for the SWE-CC Harbor adapter."""

from __future__ import annotations

import argparse
from pathlib import Path

from .adapter import SweCCAdapter


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="swe-cc",
        description=(
            "Generate Harbor task directories for SWE-CC "
            "(500 SWE-bench Verified tasks x 823 repository policy checkers)."
        ),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets/swe-cc"),
        help="Destination directory for generated Harbor task folders.",
    )
    parser.add_argument(
        "--setting",
        choices=("consolidated", "native"),
        default="consolidated",
        help=(
            "SWE-CC policy-provision setting: 'consolidated' mounts "
            "/rules/CONTRIBUTING_RULES.md in the container (default); "
            "'native' points the agent to online contributor docs."
        ),
    )
    parser.add_argument(
        "--split",
        choices=("full", "parity"),
        default="full",
        help=(
            "Task split: 'full' generates all 500 tasks; 'parity' generates a "
            "deterministic project-stratified subset across all 12 repositories."
        ),
    )
    parser.add_argument(
        "--parity-size",
        type=int,
        default=30,
        help="Number of tasks in the stratified parity subset (default: 30).",
    )
    parser.add_argument(
        "--parity-seed",
        type=int,
        default=0,
        help="Random seed for deterministic parity sampling (default: 0).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Cap the number of generated tasks.",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Generate only the specified SWE-bench instance_id(s).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing generated task directories.",
    )
    parser.add_argument(
        "--swe-cc-path",
        type=Path,
        default=None,
        help="Optional path to a local checkout of dangtruong01/swe-cc-arxiv.",
    )
    parser.add_argument(
        "--swebench-data-path",
        type=Path,
        default=None,
        help="Optional local JSON/JSONL file of SWE-bench Verified records (for offline runs).",
    )
    parser.add_argument(
        "--max-timeout-sec",
        type=float,
        default=3000.0,
        help="Agent timeout in seconds recorded in task.toml (default: 3000.0).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    adapter = SweCCAdapter(
        output_dir=args.output_dir,
        setting=args.setting,
        split=args.split,
        parity_size=args.parity_size,
        parity_seed=args.parity_seed,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        swe_cc_path=args.swe_cc_path,
        swebench_data_path=args.swebench_data_path,
        max_timeout_sec=args.max_timeout_sec,
    )
    adapter.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
