"""CLI entry point: ``uv run testsuitebench --output-dir <dir>``."""

import argparse
import logging
from pathlib import Path

from .adapter import AGENT_TIMEOUT_SEC, DEFAULT_ALLOWED_HOSTS, TestSuiteBenchAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "testsuitebench"


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks for TestSuiteBench")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Directory to write generated tasks")
    parser.add_argument("--limit", type=int, default=None, help="Generate only the first N tasks")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing tasks")
    parser.add_argument(
        "--task-ids", nargs="+", default=None,
        help="Only generate these tasks (upstream instance id, e.g. abishekvashok__cmatrix.5c082c6, or Harbor task id)",
    )
    parser.add_argument(
        "--split", choices=["full", "parity"], default="full",
        help="'full' = all 165 tasks; 'parity' = the parity subset listed in parity_task_ids.txt",
    )
    parser.add_argument(
        "--upstream-root", type=Path, default=None,
        help="Local checkout of eth-sri/testsuitebench (default: clone the pinned commit into the cache dir)",
    )
    parser.add_argument(
        "--cache-dir", type=Path, default=None,
        help="Cache for the upstream checkout and Hugging Face downloads (default: ~/.cache/harbor-testsuitebench)",
    )
    parser.add_argument(
        "--no-oracle-tests", action="store_true",
        help="Do not bundle the reference test suite into solution/ (smaller tasks; the oracle is unavailable)",
    )
    parser.add_argument(
        "--allowed-hosts", nargs="+", default=DEFAULT_ALLOWED_HOSTS,
        help="Hosts the agent may reach during the agent phase (Harbor also adds the configured inference endpoint)",
    )
    parser.add_argument("--agent-timeout-sec", type=int, default=AGENT_TIMEOUT_SEC)
    parser.add_argument("--verifier-timeout-sec", type=int, default=14400)
    parser.add_argument("--cpus", type=int, default=2)
    parser.add_argument("--memory-mb", type=int, default=16384)
    parser.add_argument("--storage-mb", type=int, default=30720)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    adapter = TestSuiteBenchAdapter(
        args.output_dir,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        upstream_root=args.upstream_root,
        cache_dir=args.cache_dir,
        bundle_oracle=not args.no_oracle_tests,
        allowed_hosts=args.allowed_hosts,
        agent_timeout_sec=args.agent_timeout_sec,
        verifier_timeout_sec=args.verifier_timeout_sec,
        cpus=args.cpus,
        memory_mb=args.memory_mb,
        storage_mb=args.storage_mb,
    )
    adapter.run()


if __name__ == "__main__":
    main()
