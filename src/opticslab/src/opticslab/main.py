"""Generate Harbor tasks from a pinned OpticsLab release."""

import argparse
from pathlib import Path

from .adapter import OpticsLabAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "opticslab"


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
    parser.add_argument("--split", choices=("test", "parity"), default="test")
    parser.add_argument(
        "--archive", type=Path, help="Use the pinned codeload tarball offline"
    )
    parser.add_argument(
        "--wheel-dir",
        type=Path,
        help="Local Linux cp313 numpy and scipy wheels for offline Docker builds",
    )
    args = parser.parse_args()

    adapter = OpticsLabAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        archive=args.archive,
        wheel_dir=args.wheel_dir,
    )

    adapter.run()


if __name__ == "__main__":
    main()
