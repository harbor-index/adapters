import argparse
import sys
from pathlib import Path

from spatialviz_bench.adapter import SpatialVizBenchAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks for SpatialViz-Bench.")
    parser.add_argument("--output-dir", type=Path, required=True, help="Directory to write task folders into.")
    parser.add_argument("--limit", type=int, default=None, help="Generate only the first N tasks.")
    parser.add_argument("--overwrite", action="store_true", help="Replace task folders that already exist.")
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Generate only these tasks, for example arrowmoving-level0-0-3-3-2.",
    )
    args = parser.parse_args()

    adapter = SpatialVizBenchAdapter(
        output_dir=args.output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
    )
    task_ids = adapter.run()
    print(f"Wrote {len(adapter.written)} tasks to {args.output_dir}")
    skipped = len(task_ids) - len(adapter.written)
    if skipped:
        print(
            f"Warning: kept {skipped} existing task folders unchanged, which may come from an older version of "
            "this adapter; pass --overwrite to replace them",
            file=sys.stderr,
        )


if __name__ == "__main__":
    main()
