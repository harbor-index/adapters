"""
Main entry point for the AgentRobustBench adapter. Do not modify any of the existing flags.
You can add any additional flags you need.

Constructs the Adapter class defined in adapter.py and calls run() to generate tasks
in the Harbor format at the configured output directory.

Examples (run from src/agentrobustbench/):
    uv run agentrobustbench --output-dir ../../datasets/agentrobustbench
    uv run agentrobustbench --split parity --output-dir ../../datasets/agentrobustbench-parity
    uv run agentrobustbench --arb-root /path/to/AgentRobustBench --groups clean transition-timeout
"""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

from .adapter import PARITY_IDS_FILE, AgentRobustBenchAdapter

# Default output dir: <repo>/datasets/<adapter_id>. Like PARITY_IDS_FILE, this
# path assumes the adapter runs from a source checkout (`uv run agentrobustbench`
# inside src/agentrobustbench), not from an installed wheel.
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "agentrobustbench"

UPSTREAM_REPO = "https://github.com/WillChow66/AgentRobustBench.git"
# Pinned upstream revision (benchmark data, parser and scorer were taken from it).
UPSTREAM_COMMIT = "bf148ac6b6276c6c351b4aba57e29b0be6565b77"
DATA_SUBDIR = Path("hf_data") / "datasets" / "api_eval"


def _clone_upstream(dest: Path) -> Path:
    subprocess.run(["git", "init", "-q", str(dest)], check=True)
    subprocess.run(["git", "-C", str(dest), "remote", "add", "origin", UPSTREAM_REPO], check=True)
    subprocess.run(["git", "-C", str(dest), "fetch", "-q", "--depth", "1", "origin", UPSTREAM_COMMIT],
                   check=True)
    subprocess.run(["git", "-C", str(dest), "checkout", "-q", "FETCH_HEAD"], check=True)
    return dest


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
    # ---- AgentRobustBench-specific flags ----
    parser.add_argument(
        "--arb-root",
        type=Path,
        default=None,
        help="Existing AgentRobustBench checkout. If omitted, the pinned upstream "
             f"commit {UPSTREAM_COMMIT[:7]} is cloned into a temporary directory.",
    )
    parser.add_argument(
        "--split",
        choices=("full", "parity", "sanity"),
        default="full",
        help="full: all 3,721 cases. parity: the stratified subset listed in "
             "parity_task_ids.txt. sanity: one parity task per group (23 cases).",
    )
    parser.add_argument(
        "--groups",
        nargs="+",
        default=None,
        help="Only generate these groups, e.g. clean realistic-typos same-name-a cd-ab "
             "transition-timeout",
    )
    parser.add_argument(
        "--write-parity-ids",
        action="store_true",
        help="Regenerate parity_task_ids.txt (stratified sample) and exit.",
    )
    parser.add_argument("--parity-per-group", type=int, default=10,
                        help="Tasks per group in the parity sample (23 groups).")
    parser.add_argument("--seed", type=int, default=42, help="Seed for the parity sample.")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        root = args.arb_root
        if root is None:
            print(f"Cloning {UPSTREAM_REPO} @ {UPSTREAM_COMMIT[:7]} ...", file=sys.stderr)
            root = _clone_upstream(Path(tmp) / "AgentRobustBench")
        data_dir = Path(root) / DATA_SUBDIR

        adapter = AgentRobustBenchAdapter(
            args.output_dir,
            overwrite=args.overwrite,
            limit=args.limit,
            task_ids=args.task_ids,
            data_dir=data_dir,
            split=args.split,
            groups=args.groups,
        )

        if args.write_parity_ids:
            ids = adapter.sample_parity_ids(adapter.all_cases(), args.parity_per_group, args.seed)
            header = (
                "# AgentRobustBench parity subset: stratified sample of "
                f"{args.parity_per_group} tasks per group (23 groups), seed {args.seed}.\n"
                "# Regenerate with: uv run agentrobustbench --write-parity-ids "
                f"--parity-per-group {args.parity_per_group} --seed {args.seed}\n"
            )
            PARITY_IDS_FILE.write_text(header + "\n".join(ids) + "\n", encoding="utf-8")
            print(f"Wrote {len(ids)} parity task ids to {PARITY_IDS_FILE}")
            return

        adapter.run()


if __name__ == "__main__":
    main()
