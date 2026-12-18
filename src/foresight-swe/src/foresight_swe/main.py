"""CLI entry point for generating Foresight-SWE Harbor tasks."""

from __future__ import annotations

import argparse
from pathlib import Path

from foresight_swe.adapter import ForesightSweAdapter


def _parse_task_ids(raw: list[str] | None) -> list[str] | None:
    if not raw:
        return None
    out: list[str] = []
    for item in raw:
        for part in item.split(","):
            s = part.strip()
            if s:
                out.append(s)
    return out or None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="foresight-swe",
        description="Generate Harbor task directories for Foresight-SWE (arXiv:2611.01181).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets/foresight-swe"),
        help="Directory where generated Harbor tasks will be written.",
    )
    parser.add_argument(
        "--split",
        choices=("full", "parity", "verified125", "raw212"),
        default="full",
        help=(
            "Dataset split to generate: 'full' (121 verified offline Oracle=100% / No-op=0% tasks, default), "
            "'parity' (frozen 12-task parity subset), 'verified125' (121 offline + 4 online-only Oracle=100% tasks), "
            "or 'raw212' (all 212 unmodified upstream instances including upstream-unsatisfiable/drifted cases)."
        ),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of tasks to generate.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing generated task directories.",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Specific upstream instance IDs or sanitized task names to generate (space- or comma-separated).",
    )
    parser.add_argument(
        "--dataset-path",
        type=Path,
        default=None,
        help="Optional local path to verified.jsonl (defaults to downloading pinned HF revision).",
    )
    parser.add_argument(
        "--no-verify-checksum",
        action="store_true",
        help="Skip SHA-256 verification of verified.jsonl.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    adapter = ForesightSweAdapter(
        output_dir=args.output_dir,
        dataset_path=args.dataset_path,
        split=args.split,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=_parse_task_ids(args.task_ids),
        verify_checksum=not args.no_verify_checksum,
    )
    generated = adapter.run()
    print(f"Generated {len(generated)} Foresight-SWE task(s) in {args.output_dir}")


if __name__ == "__main__":
    main()
