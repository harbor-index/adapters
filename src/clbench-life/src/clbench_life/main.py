"""Generate CL-bench Life tasks for Harbor.

uv run clbench-life --output-dir ../../datasets/clbench-life
uv run clbench-life --split parity --output-dir ../../datasets/clbench-life-parity
uv run clbench-life --task-ids clbench-life-39160f2f --output-dir /tmp/clbench-life
"""

import argparse
from pathlib import Path

from .adapter import EXCLUDED_TASKS, CLBenchLifeAdapter

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "clbench-life"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="where to write the tasks")
    parser.add_argument("--limit", type=int, help="write only the first N selected tasks")
    parser.add_argument("--overwrite", action="store_true", help="replace tasks that already exist")
    parser.add_argument(
        "--task-ids", nargs="+", metavar="ID", help="upstream's task_id or task names (clbench-life-39160f2f)"
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity", "upstream"],
        default="full",
        help=f"full (default): all but the {len(EXCLUDED_TASKS)} tasks with wrong rubrics in EXCLUDED_TASKS "
        "(adapter.py); parity: 5 of these from each of the 9 subcategories (45 tasks); upstream: all 405",
    )
    parser.add_argument(
        "--agent-network",
        choices=["allowlist", "public"],
        default="allowlist",
        help="allowlist (default): during the run the agent reaches only its model's API, because the rubrics "
        "are public; public: no limit, for hosts where Harbor can't set one",
    )
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        metavar="DIR",
        help='read "CL-bench Life.jsonl" from this folder instead of downloading it',
    )
    args = parser.parse_args()

    try:
        adapter = CLBenchLifeAdapter(
            args.output_dir,
            limit=args.limit,
            overwrite=args.overwrite,
            task_ids=args.task_ids,
            split=args.split,
            upstream_dir=args.upstream_dir,
            agent_network=args.agent_network,
        )
        written = adapter.run()
    except (OSError, ValueError) as error:  # download and file errors, bad arguments
        parser.exit(1, f"clbench-life: {error}\n")
    print(f"Wrote {len(written)} tasks to {args.output_dir}")
    if adapter.others:
        print(f"The folder also has {len(adapter.others)} tasks that are not in the {args.split} split, for example")
        print(f"{adapter.others[0]}. Harbor would run them too, so delete them or use an empty folder.")


if __name__ == "__main__":
    main()
