"""Generate real-image transcription tasks, using public upstream data."""

import argparse
from pathlib import Path

from .adapter import BraillebenchAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path, default=Path("datasets/braillebench")
    )
    parser.add_argument(
        "--upstream-dir", type=Path, help="Local pinned upstream checkout"
    )
    parser.add_argument(
        "--split",
        choices=["grade-2", "parity"],
        default="grade-2",
        help="parity aliases the full 44-image grade-2 split",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    try:
        adapter = BraillebenchAdapter(
            output_dir=args.output_dir,
            source=args.upstream_dir,
            task_ids=args.task_ids,
            limit=args.limit,
            overwrite=args.overwrite,
        )
        made, skipped = adapter.run()
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"BrailleBench {args.split}: {made} generated, {skipped} skipped")


if __name__ == "__main__":
    main()
