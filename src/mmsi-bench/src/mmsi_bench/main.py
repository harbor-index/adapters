"""Command line entry point: generate MMSI-Bench tasks for Harbor."""

import argparse
from pathlib import Path

from .adapter import generate
from .data import ensure_tsv


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mmsi-bench", description="Generate Harbor tasks from the official MMSI-Bench TSV."
    )
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/mmsi-bench"))
    parser.add_argument("--limit", type=int, help="generate at most this many tasks")
    parser.add_argument("--overwrite", action="store_true", help="replace existing task directories")
    parser.add_argument("--task-ids", nargs="+", help="mmsi-bench-<index> or <index>")
    parser.add_argument("--tsv", type=Path, help="local copy of MMSI_bench.tsv (MD5-checked)")
    parser.add_argument("--cache-dir", type=Path, default=Path("~/.cache/harbor-mmsi-bench"))
    args = parser.parse_args(argv)
    try:
        tsv = ensure_tsv(args.tsv, args.cache_dir)
        written = generate(tsv, args.output_dir, args.task_ids, args.limit, args.overwrite)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Wrote {len(written)} task(s) to {args.output_dir}")
    return 0
