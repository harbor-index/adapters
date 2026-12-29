"""CLI entry point: generate Harbor tasks for MCP-RepairBench.

    uv run mcp-repairbench --output-dir datasets/mcp-repairbench
"""

import argparse
from pathlib import Path

from .adapter import CONDITIONS, DEFAULT_CONDITION, MCPRepairBenchAdapter

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "mcp-repairbench"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks for MCP-RepairBench (v1.0.0, 60 cases).")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Directory to write generated tasks")
    parser.add_argument("--limit", type=int, default=None, help="Generate only the first N tasks")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing tasks")
    parser.add_argument("--task-ids", nargs="+", default=None, help="Only generate these task IDs (case ids)")
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="'parity' generates the deterministic stratified parity subset (16 of 60 cases)",
    )
    parser.add_argument(
        "--condition",
        choices=sorted(CONDITIONS),
        default=DEFAULT_CONDITION,
        help="Agent-visible input condition from the benchmark (default: issue-only, the standard condition)",
    )
    parser.add_argument(
        "--benchmark-dir",
        type=Path,
        default=None,
        help="Local checkout of mcp-repair/mcp-repair-bench at tag v1.0.0 (default: cloned into ~/.cache)",
    )
    parser.add_argument(
        "--allow-unpinned",
        action="store_true",
        help="Allow a --benchmark-dir that is not the clean v1.0.0 release commit (not for published datasets)",
    )
    args = parser.parse_args()

    adapter = MCPRepairBenchAdapter(
        args.output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        benchmark_dir=args.benchmark_dir,
        condition=args.condition,
        split=args.split,
        allow_unpinned=args.allow_unpinned,
    )
    adapter.run()


if __name__ == "__main__":
    main()
