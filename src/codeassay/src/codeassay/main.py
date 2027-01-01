"""Command line entry point of the CodeAssay adapter: ``uv run codeassay --output-dir <path>``."""

import argparse
from pathlib import Path

from .adapter import CodeAssayAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "codeassay"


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
        help="Only generate these task IDs (upstream IDs such as task018)",
    )
    parser.add_argument(
        "--codeassay-dir",
        type=Path,
        default=None,
        help="Use an existing CodeAssay checkout at the pinned commit instead of cloning it (tag extension-2026)",
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")

    adapter = CodeAssayAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        codeassay_dir=args.codeassay_dir,
    )

    try:
        adapter.run()
    except RuntimeError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
