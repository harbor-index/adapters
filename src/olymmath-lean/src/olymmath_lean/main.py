"""Generate OlymMATH-LEAN tasks for Harbor."""

import argparse
from pathlib import Path

from .adapter import OlymMathLeanAdapter
from .parity import PARITY_IDS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path, default=Path("datasets/olymmath-lean")
    )
    parser.add_argument("--source", type=Path, help="Pinned OlymMATH-LEAN.jsonl file")
    parser.add_argument(
        "--split", choices=["verified-76", "parity"], default="verified-76"
    )
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if args.split == "parity":
        if args.task_ids and not set(args.task_ids).issubset(PARITY_IDS):
            parser.error("Task outside the fixed parity subset")
        args.task_ids = args.task_ids or PARITY_IDS
        if args.output_dir.is_dir() and any(
            p.parent.name not in PARITY_IDS for p in args.output_dir.glob("*/task.toml")
        ):
            parser.error("Use a separate output directory for the parity subset")
    try:
        made, skipped = OlymMathLeanAdapter(
            args.output_dir, args.source, args.task_ids, args.limit, args.overwrite
        ).run()
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"OlymMATH-LEAN: {made} generated, {skipped} skipped")


if __name__ == "__main__":
    main()
