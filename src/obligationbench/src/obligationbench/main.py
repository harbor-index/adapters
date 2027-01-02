"""Generate ObligationBench tasks for Harbor.

uv run obligationbench --output-dir ../../datasets/obligationbench
uv run obligationbench --split parity --output-dir ../../datasets/obligationbench-parity
uv run obligationbench --task-ids obligationbench-92d571cd --output-dir /tmp/obligationbench
"""

import argparse
from pathlib import Path

from .adapter import ObligationBenchAdapter

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "obligationbench"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="where to write the tasks")
    parser.add_argument("--limit", type=int, help="write only the first N selected tasks")
    parser.add_argument("--overwrite", action="store_true", help="replace tasks that already exist")
    parser.add_argument(
        "--task-ids", nargs="+", metavar="ID", help="upstream's instance_id or task names (obligationbench-92d571cd)"
    )
    parser.add_argument(
        "--split",
        choices=["positive", "full", "parity"],
        default="positive",
        help="positive (default): the 120 tasks with obligations, which upstream's metrics are computed on; "
        "full: also the 120 without, where the right answer is an empty list; "
        "parity: 20%% of the positive ones in each domain (24 tasks)",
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
        help="read a local ObligationGuard checkout instead of downloading from GitHub",
    )
    args = parser.parse_args()

    try:
        adapter = ObligationBenchAdapter(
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
        parser.exit(1, f"obligationbench: {error}\n")
    print(f"Wrote {len(written)} tasks to {args.output_dir}")


if __name__ == "__main__":
    main()
