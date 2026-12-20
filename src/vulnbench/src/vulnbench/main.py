import argparse
import logging
import sys
from pathlib import Path

from vulnbench.adapter import VulnBenchAdapter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks from Snyk VulnBench 2.0 (pinned upstream commit)."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("datasets") / "vulnbench",
        help="Where to write task directories (default: datasets/vulnbench)",
    )
    parser.add_argument("--limit", type=int, default=None, help="Generate at most N tasks")
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace existing task directories"
    )
    parser.add_argument(
        "--task-ids", nargs="+", default=None, help="Only these task ids (e.g. conduit)"
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Existing snyk-vulnbench checkout (default: clone the pinned commit into the cache)",
    )
    parser.add_argument(
        "--cache-dir", type=Path, default=None, help="Where to clone upstream snyk-vulnbench"
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        VulnBenchAdapter(
            output_dir=args.output_dir,
            source_dir=args.source_dir,
            cache_dir=args.cache_dir,
            task_ids=args.task_ids,
            limit=args.limit,
            overwrite=args.overwrite,
        ).run()
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        logging.error("%s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
