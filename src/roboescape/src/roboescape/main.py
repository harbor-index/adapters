"""Generate the pinned release, the approved Basic subset, or specific tasks."""

import argparse
from pathlib import Path

from .adapter import RoboEscapeAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--data-dir", type=Path, help="Optional offline root containing levels/"
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument(
        "--task-ids", nargs="+", help="Space or comma separated level ids"
    )
    parser.add_argument("--split", default="full", choices=["full", "parity"])
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("limit must be positive")
    ids = {v for item in (args.task_ids or []) for v in item.split(",")}
    try:
        written = RoboEscapeAdapter(args.output_dir, args.data_dir).run(
            split=args.split, task_ids=ids, limit=args.limit, overwrite=args.overwrite
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Wrote {len(written)} tasks to {args.output_dir}")


if __name__ == "__main__":
    main()
