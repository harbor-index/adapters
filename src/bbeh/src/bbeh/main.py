"""Generate BIG-Bench Extra Hard Mini tasks for Harbor."""

import argparse
import json
from pathlib import Path

from .adapter import BBEHAdapter, select


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/bbeh"))
    parser.add_argument("--source-dir", type=Path, help="Local google-deepmind/bbeh checkout for offline use")
    parser.add_argument("--split", choices=("mini", "parity"), default="mini")
    parser.add_argument("--task-ids", nargs="+", help="Space- or comma-separated IDs, e.g. bbeh-mini-0003")
    parser.add_argument("--limit", type=int, help="Limit the number of tasks after filtering")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing generated tasks")
    parser.add_argument("--list-ids", action="store_true", help="Print the selected IDs as JSON without downloading")
    args = parser.parse_args()
    ids = None if args.task_ids is None else [s for item in args.task_ids for s in item.split(",")]
    try:
        if args.list_ids:
            print(json.dumps(list(select(args.split, ids, args.limit))))
            return
        tasks = BBEHAdapter(args.output_dir, args.source_dir).run(args.split, ids, args.limit, args.overwrite)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"Generated {len(tasks)} BBEH Mini tasks in {args.output_dir}")


if __name__ == "__main__":
    main()
