"""Entry point: generate the ClawArena Harbor tasks (one per scenario).

    uv run clawarena --output-dir ../../datasets/clawarena [--task-ids hil_s1 ...]
"""

import argparse
from pathlib import Path

from .adapter import ClawArenaAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "clawarena"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write generated tasks",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Generate only the first N tasks",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing tasks",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs",
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=None,
        help="Existing checkout of https://github.com/aiming-lab/ClawArena at the pinned "
        "commit (default: clone into ~/.cache/harbor-clawarena/)",
    )
    args = parser.parse_args()

    adapter = ClawArenaAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        source_dir=args.source_dir,
    )

    adapter.run()


if __name__ == "__main__":
    main()
