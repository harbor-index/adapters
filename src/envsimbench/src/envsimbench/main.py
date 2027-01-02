"""CLI entry point for the EnvSimBench Harbor adapter."""

from __future__ import annotations

import argparse
from pathlib import Path

from .adapter import (
    EnvsimbenchAdapter,
    find_adapter_root,
    select_stratified_parity_ids,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="envsimbench",
        description="Generate Harbor task directories from EnvSimBench.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets/envsimbench"),
        help="Destination directory for generated Harbor task folders.",
    )
    parser.add_argument(
        "--split",
        choices=("full", "parity"),
        default="full",
        help="Dataset split to emit: 'full' (400 tasks) or 'parity' (40 stratified tasks).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional maximum number of tasks to generate.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing task directories if already present.",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Generate only the specified task IDs (e.g., envsimbench-000 envsimbench-001).",
    )
    parser.add_argument(
        "--data-file",
        type=Path,
        default=None,
        help="Optional local path to 9.choice_final_combined-167env.json (SHA-256 verified).",
    )
    parser.add_argument(
        "--network-mode",
        choices=("public", "no-network"),
        default="public",
        help=(
            "Network policy for [agent] and [verifier.environment]. "
            "Defaults to 'public' for cross-platform Docker compatibility "
            "(including WSL2 kernels lacking CONFIG_NFT_FIB_INET); pass "
            "'no-network' on Linux/cloud hosts with Harbor egress control."
        ),
    )
    parser.add_argument(
        "--write-parity-scope",
        action="store_true",
        help="Regenerate scope-task-ids.txt with the deterministic 40-task parity split.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    adapter = EnvsimbenchAdapter(
        output_dir=args.output_dir,
        data_file=args.data_file,
        split=args.split,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        network_mode=args.network_mode,
    )

    if args.write_parity_scope:
        parity_ids = select_stratified_parity_ids(adapter.records)
        adapter_root = find_adapter_root() or Path.cwd()
        scope_path = adapter_root / "scope-task-ids.txt"
        with scope_path.open("w", encoding="utf-8", newline="\n") as f:
            f.write(
                "# Deterministic 40-task (10%) stratified parity split for EnvSimBench\n"
            )
            for tid in parity_ids:
                f.write(f"{tid}\n")
        print(f"Wrote {len(parity_ids)} parity task IDs to {scope_path}")
        return 0

    generated = adapter.run()
    print(f"Generated {len(generated)} EnvSimBench tasks in {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
