"""Generate SSI-Bench tasks for Harbor."""

import argparse
from pathlib import Path

from .adapter import SSIBenchAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument(
        "--source-dir", type=Path, help="Local HF snapshot containing SSI_Bench.tsv"
    )
    parser.add_argument(
        "--limit", type=int, help="Cap the number of selected questions"
    )
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace existing SSI tasks"
    )
    parser.add_argument(
        "--task-ids", nargs="+", help="Source or directory IDs, e.g. 37 ssi-0008"
    )
    parser.add_argument("--split", choices=("full", "test", "parity"), default="full")
    args = parser.parse_args()
    try:
        count = SSIBenchAdapter(**vars(args)).run()
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Generated {count} SSI-Bench tasks in {args.output_dir}")


if __name__ == "__main__":
    main()
