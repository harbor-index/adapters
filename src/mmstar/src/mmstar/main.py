"""Generate MMStar Harbor tasks.

    uv run mmstar --output-dir ../../datasets/mmstar                   # all 1,500 tasks
    uv run mmstar --split parity --output-dir ../../datasets/mmstar-parity
    uv run mmstar --task-ids mmstar-0000 17 --output-dir /tmp/x
"""

import argparse
from pathlib import Path

from .adapter import MMStarAdapter

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "mmstar"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Directory to write generated tasks")
    parser.add_argument("--limit", type=int, default=None, help="Generate only the first N selected tasks (N >= 1); a rerun covers the same N")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing tasks")
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these tasks: Harbor names (mmstar-0017 or mmstar/mmstar__mmstar-0017) or upstream indices (17). Unknown ids are an error",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="full: all 1,500 questions; parity: 10%% of each of the 18 sub-axes (seed 42)",
    )
    parser.add_argument("--tsv", type=Path, default=None, help="Use a local copy of MMStar.tsv instead of downloading it")
    args = parser.parse_args()

    adapter = MMStarAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        tsv_path=args.tsv,
    )
    written = adapter.run()
    print(f"Wrote {len(written)} tasks to {args.output_dir}")


if __name__ == "__main__":
    main()
