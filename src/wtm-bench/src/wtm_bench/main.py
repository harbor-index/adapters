"""Generate the pinned public bench split; no model API is called."""
import argparse
from pathlib import Path
from .adapter import WTMBenchAdapter, validate_selectors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--upstream-dir", type=Path, required=True)
    parser.add_argument("--bench-parquet", type=Path, required=True)
    parser.add_argument("--split", choices=("bench", "parity"), default="bench",
                        help="bench: all 150 tasks (default); parity: the fixed 15-task sample")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    try:
        validate_selectors(args.split, args.task_ids, args.limit)
    except ValueError as error:
        parser.error(str(error))
    WTMBenchAdapter(**vars(args)).run()


if __name__ == "__main__":
    main()
