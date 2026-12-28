"""Generate the original 14 DevRev v1 tasks with executable reference solutions."""

import argparse
from pathlib import Path

from .adapter import DIGESTS, EnterpriseBenchAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=Path("registry/l1-l2-bench"),
                        help="Export from 'harbor download Enterprise-Bench/l1-l2-bench'")
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/enterprisebench"))
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--task-ids", nargs="+", choices=list(DIGESTS))
    args = parser.parse_args()
    try:
        tasks = EnterpriseBenchAdapter(**vars(args)).run()
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"Generated {len(tasks)} task(s) in {args.output_dir}")


if __name__ == "__main__":
    main()
