"""Create EEGAgentBench tasks for Harbor."""

import argparse
import logging
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from eegagentbench.adapter import TASKS, UPSTREAM_COMMIT, EegAgentBenchAdapter, check_commit, fetch_upstream
else:
    from .adapter import TASKS, UPSTREAM_COMMIT, EegAgentBenchAdapter, check_commit, fetch_upstream

DEFAULT_OUTPUT_DIR = Path("datasets") / "eegagentbench"
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-eegagentbench"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description="Create EEGAgentBench tasks for Harbor")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--limit", type=int, default=None, help="Only the first N tasks")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing task directories")
    parser.add_argument("--task-ids", nargs="+", default=None,
                        help="Upstream scenario ids or Harbor task names")
    parser.add_argument("--tasks", nargs="+", default=list(TASKS), choices=list(TASKS),
                        help="Benchmark tasks to include (default: all four)")
    parser.add_argument("--split", choices=["full", "parity"], default="full",
                        help="parity: the fixed 87-task subset used for parity runs")
    parser.add_argument("--agent-network", choices=["allowlist", "public"], default="allowlist",
                        help="public drops the agent network allowlist, for environments "
                        "that cannot apply one (the agent can then reach the public answers)")
    parser.add_argument("--source-dir", type=Path, default=None,
                        help=f"Existing EEGAgentBench checkout at {UPSTREAM_COMMIT[:12]}")
    args = parser.parse_args()

    if args.source_dir:
        check_commit(args.source_dir)
    source = args.source_dir or fetch_upstream(DEFAULT_CACHE_DIR)
    EegAgentBenchAdapter(
        args.output_dir, source, tasks=args.tasks, task_ids=args.task_ids,
        limit=args.limit, overwrite=args.overwrite, split=args.split,
        agent_network=args.agent_network,
    ).run()


if __name__ == "__main__":
    main()
