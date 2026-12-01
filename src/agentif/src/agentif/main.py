"""CLI entry point: `uv run agentif --output-dir <dir>` (run from src/agentif/)."""

import argparse
from pathlib import Path

from .adapter import DEFAULT_CACHE_DIR, AgentIFAdapter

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
        help="Only generate these task IDs (e.g. agentif-000 agentif-549)",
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
    args = parser.parse_args()

    adapter = AgentIFAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        source=args.source,
        cache_dir=args.cache_dir,
    )
    written = adapter.run()
    print(f"Wrote {len(written)} task(s) to {args.output_dir}")


if __name__ == "__main__":
    main()
