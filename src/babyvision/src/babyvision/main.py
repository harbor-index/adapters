"""Generate BabyVision tasks for Harbor.

uv run babyvision --output-dir ../../datasets/babyvision
uv run babyvision --split parity --output-dir ../../datasets/babyvision-parity
uv run babyvision --task-ids 445 babyvision-0464 --output-dir /tmp/babyvision
"""

import argparse
from pathlib import Path

from .adapter import BabyVisionAdapter

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "babyvision"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="where to write the tasks")
    parser.add_argument("--limit", type=int, help="write only the first N selected tasks")
    parser.add_argument("--overwrite", action="store_true", help="replace tasks that already exist")
    parser.add_argument(
        "--task-ids", nargs="+", metavar="ID", help="upstream IDs (445) or task names (babyvision-0445)"
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="full (default): all 388 questions; parity: 49 for a first check, 10%% of each subtype "
        "and the 10 images with a wrong file extension",
    )
    parser.add_argument(
        "--agent-network",
        choices=["allowlist", "public"],
        default="allowlist",
        help="allowlist (default): during the run the agent reaches only its model's API, because the answers "
        "are public; public: no limit, for hosts where Harbor can't set one",
    )
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        metavar="DIR",
        help="read a local BabyVision checkout instead of downloading from GitHub",
    )
    args = parser.parse_args()

    try:
        adapter = BabyVisionAdapter(
            args.output_dir,
            limit=args.limit,
            overwrite=args.overwrite,
            task_ids=args.task_ids,
            split=args.split,
            checkout=args.upstream_dir,
            agent_network=args.agent_network,
        )
        written = adapter.run()
    except (OSError, ValueError) as error:  # download and file errors, bad arguments
        parser.exit(1, f"babyvision: {error}\n")
    print(f"Wrote {len(written)} tasks to {args.output_dir}")


if __name__ == "__main__":
    main()
