"""CLI entry point for the MathConstruct Harbor adapter."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mathconstruct.adapter import (
    DEFAULT_UPSTREAM_REPO,
    DEFAULT_UPSTREAM_REV,
    DEFAULT_VARIATIONS,
    MathConstructAdapter,
    summarize_harbor_job,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mathconstruct",
        description="Generate Harbor task directories for the MathConstruct benchmark.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets/mathconstruct"),
        help="Destination directory for generated Harbor tasks (default: datasets/mathconstruct).",
    )
    parser.add_argument(
        "--split",
        choices=("full", "original", "parity"),
        default="full",
        help=(
            "Task split to generate: 'full' (all 121 classes x up to 4 variations = 455 tasks), "
            "'original' (121 original competition problems), or 'parity' (20 domain-stratified "
            "complete problem classes = 77 tasks)."
        ),
    )
    parser.add_argument(
        "--variations",
        type=int,
        default=DEFAULT_VARIATIONS,
        help=f"Maximum variations per problem class via generate_multiple (default: {DEFAULT_VARIATIONS}).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate at most N tasks after filtering.",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help=(
            "Explicit task IDs (e.g. bmo-shortlist-2008-n1-v0) or problem class names "
            "(e.g. bmo-shortlist-2008-n1) to generate."
        ),
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing task directories in --output-dir.",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Optional local checkout of eth-sri/mathconstruct (skips downloading archive).",
    )
    parser.add_argument(
        "--upstream-repo",
        type=str,
        default=DEFAULT_UPSTREAM_REPO,
        help=f"Upstream MathConstruct GitHub repository URL (default: {DEFAULT_UPSTREAM_REPO}).",
    )
    parser.add_argument(
        "--upstream-rev",
        type=str,
        default=DEFAULT_UPSTREAM_REV,
        help=f"Pinned upstream commit SHA (default: {DEFAULT_UPSTREAM_REV}).",
    )
    parser.add_argument(
        "--no-verify-oracles",
        action="store_true",
        help="Skip in-process parse_and_check verification of generated oracle solutions.",
    )
    parser.add_argument(
        "--score-job",
        type=Path,
        default=None,
        help="Compute MathConstruct micro_acc, macro avg_acc, and all_correct for a Harbor job directory.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.score_job is not None:
        summary = summarize_harbor_job(args.score_job.expanduser().resolve())
        print(json.dumps(summary, indent=2))
        return 0

    adapter = MathConstructAdapter(
        output_dir=args.output_dir,
        source_dir=args.source_dir,
        upstream_repo=args.upstream_repo,
        upstream_rev=args.upstream_rev,
        split=args.split,
        n_variations=args.variations,
        verify_oracles=not args.no_verify_oracles,
        overwrite=args.overwrite,
    )
    written = adapter.run(task_ids=args.task_ids, limit=args.limit)
    print(
        f"Generated {len(written)} MathConstruct task(s) "
        f"(split={args.split}, rev={args.upstream_rev[:12]}) in {adapter.output_dir}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
