import argparse
from pathlib import Path

from .adapter import REVISION, RefspatialBenchAdapter


def main():
    parser = argparse.ArgumentParser(description="Generate RefSpatial-Bench tasks.")
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/refspatial-bench"))
    parser.add_argument("--cache-dir", type=Path,
                        default=Path.home() / ".cache" / "refspatial-bench" / REVISION)
    parser.add_argument("--split", choices=["full", "parity", "location", "placement", "unseen"],
                        default="full")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--task-ids", nargs="+", help="Task directory names, space separated")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    try:
        adapter = RefspatialBenchAdapter(**vars(args))
        ids = adapter.run()
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"Generated {len(ids)} tasks in {args.output_dir}")


if __name__ == "__main__":
    main()
