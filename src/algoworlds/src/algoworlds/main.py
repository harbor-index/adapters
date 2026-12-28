"""CLI entry point for the AlgoWorlds Harbor adapter."""

import argparse
from pathlib import Path

from .adapter import DEFAULT_AGENT_ALLOWED_HOSTS, AlgoworldsAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "algoworlds"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks for AlgoWorlds.")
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
        help="Only generate these task IDs (e.g. fleet-dispatch-l2-instance-3-mediated)",
    )
    parser.add_argument(
        "--split",
        choices=("full", "parity"),
        default="full",
        help="full: all 216 playable worlds; parity: the 36-world parity subset",
    )
    parser.add_argument(
        "--algoworlds-repo",
        type=Path,
        default=None,
        help="Existing AlgoWorlds checkout at the pinned commit (default: clone into ~/.cache)",
    )
    parser.add_argument(
        "--agent-timeout-sec",
        type=float,
        default=3600.0,
        help="Harbor [agent].timeout_sec written into each task.toml",
    )
    parser.add_argument(
        "--agent-network",
        choices=("allowlist", "public", "no-network"),
        default="allowlist",
        help=(
            "Agent egress policy. Defaults to an allowlist of model-service hosts: "
            "the release is public on GitHub, including every hidden instance and "
            "certificate, so unrestricted egress would expose the graded world. "
            "no-network allows only the world runtime."
        ),
    )
    parser.add_argument(
        "--agent-allowed-hosts",
        nargs="+",
        default=None,
        help=(
            "Hosts reachable when --agent-network=allowlist (the world runtime is "
            f"always added). Default: {' '.join(DEFAULT_AGENT_ALLOWED_HOSTS)}"
        ),
    )
    args = parser.parse_args()

    adapter = AlgoworldsAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        algoworlds_repo=args.algoworlds_repo,
        agent_timeout_sec=args.agent_timeout_sec,
        agent_network=args.agent_network,
        agent_allowed_hosts=args.agent_allowed_hosts,
    )
    adapter.run()


if __name__ == "__main__":
    main()
