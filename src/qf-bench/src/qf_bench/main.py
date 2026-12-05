"""Generate the 25 selected and supplemental QF-Bench tasks, or a repeatable subset."""

import argparse
from pathlib import Path

from .adapter import QFBenchAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path, default=Path("datasets/qf-bench"),
        help="Directory to receive one Harbor task directory per task ID",
    )
    parser.add_argument(
        "--repo-path", type=Path,
        help="Use a local Git repository containing the pinned commits for the requested tasks (offline)",
    )
    parser.add_argument("--split", choices=("full", "parity"), default="full")
    parser.add_argument("--task-ids", nargs="+", help="Generate specific IDs from the selected split")
    parser.add_argument("--limit", type=int, help="Maximum number of selected tasks to generate")
    parser.add_argument("--overwrite", action="store_true", help="Replace previously generated tasks")
    args = parser.parse_args()
    try:
        generated = QFBenchAdapter(**vars(args)).run()
    except (OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    for task in generated:
        print(task)


if __name__ == "__main__":
    main()
