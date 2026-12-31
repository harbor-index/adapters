"""CLI entry point: `uv run agentif --output-dir <dir>` (run from src/agentif/)."""

import argparse
import sys
from pathlib import Path

from .adapter import DEFAULT_CACHE_DIR, PARITY_SEED, PARITY_SIZE, SANITY_SIZE, AgentIFAdapter, SelectionError

# Default output dir: <repo>/datasets/agentif
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "agentif"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks from AgentIF.")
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
        help="Generate only the first N tasks (full split only; not with --task-ids)",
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
        help="Only generate these task IDs, e.g. agentif-000 agentif-549 (full split only; not with --limit)",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help="Local AgentIF checkout or eval.json (must match the pinned sha256). "
        "Default: download data/eval.json from the pinned upstream commit.",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help="Where the downloaded eval.json is cached",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity", "sanity"],
        default="full",
        help=f"full: all 707 tasks (default). parity: the fixed {PARITY_SIZE}-task sample (seed "
        f"{PARITY_SEED}, see README). sanity: the first {SANITY_SIZE} of that sample, for the sanity "
        "stage. A parity or sanity output directory must hold nothing but that sample.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Do not write anything; exit 1 unless --output-dir holds exactly the selected tasks, "
        "byte-identical to a fresh generation.",
    )
    parser.add_argument(
        "--export-upstream-dir",
        type=Path,
        default=None,
        help="Instead of generating tasks, write the selected upstream records to <dir>/eval.json "
        "for upstream `run.sh --input-dir <dir>`. The directory must be new or hold only that eval.json.",
    )
    parser.add_argument(
        "--id-map",
        type=Path,
        default=None,
        help="With --export-upstream-dir: where to write the task-id mapping "
        "(default: <dir>.ids.json next to the directory, never inside it).",
    )
    args = parser.parse_args()

    try:
        adapter = AgentIFAdapter(
            args.output_dir,
            overwrite=args.overwrite,
            limit=args.limit,
            task_ids=args.task_ids,
            source=args.source,
            cache_dir=args.cache_dir,
            split=args.split,
        )
        if args.export_upstream_dir:
            n = adapter.export_upstream(args.export_upstream_dir, args.id_map)
            print(f"Wrote {n} upstream record(s) to {args.export_upstream_dir / 'eval.json'}")
            return
        if args.check:
            problems = adapter.check_output_dir()
            for problem in problems:
                print(problem, file=sys.stderr)
            print(f"{args.output_dir}: {'OK' if not problems else f'{len(problems)} problem(s)'}")
            sys.exit(1 if problems else 0)
        written = adapter.run()
    except SelectionError as exc:
        parser.error(str(exc))
    print(f"Wrote {len(written)} task(s) to {args.output_dir}")


if __name__ == "__main__":
    main()
