"""Command line entry point: generate MMSI-Bench tasks for Harbor."""

import argparse
from pathlib import Path

from .adapter import MMSIBenchAdapter
from .data import ensure_tsv, load_parity_ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mmsi-bench", description="Generate Harbor tasks from the official MMSI-Bench TSV."
    )
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/mmsi-bench"))
    parser.add_argument("--limit", type=int, help="generate at most this many tasks")
    parser.add_argument("--overwrite", action="store_true", help="replace existing task directories")
    parser.add_argument("--task-ids", nargs="+", help="mmsi-bench-<index> or <index>")
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="'parity': only the 100 questions of the parity experiments (parity_subset.txt)",
    )
    parser.add_argument("--tsv", type=Path, help="local copy of MMSI_bench.tsv (MD5-checked)")
    parser.add_argument("--cache-dir", type=Path, default=Path("~/.cache/harbor-mmsi-bench"))
    args = parser.parse_args(argv)
    task_ids = args.task_ids
    if args.split == "parity":
        if task_ids:
            parser.error("--task-ids cannot be used with --split parity")
        task_ids = [str(i) for i in load_parity_ids()]
    try:
        tsv = ensure_tsv(args.tsv, args.cache_dir)
        adapter = MMSIBenchAdapter(
            output_dir=args.output_dir,
            tsv=tsv,
            limit=args.limit,
            overwrite=args.overwrite,
            task_ids=task_ids,
        )
        written = adapter.run()
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Wrote {len(written)} task(s) to {args.output_dir}")
    return 0
