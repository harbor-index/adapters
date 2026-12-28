"""Command line entry point: ``uv run trialagentbench --output-dir DIR``."""

from __future__ import annotations

import argparse
from pathlib import Path

from .adapter import SPLITS, AdapterError, TrialAgentBenchAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = (
    Path(__file__).resolve().parents[4] / "datasets" / "trialagentbench"
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for TrialAgentBench (TrialEval)."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Where to write tasks",
    )
    parser.add_argument("--limit", type=int, help="Generate only the first N tasks")
    parser.add_argument(
        "--overwrite", action="store_true", help="Replace tasks that already exist"
    )
    parser.add_argument("--task-ids", nargs="+", help="Only generate these task IDs")
    parser.add_argument(
        "--split",
        choices=SPLITS,
        default="headline",
        help="headline: the 84 tasks of the headline panel; "
        "parity: the 9 of them in the parity experiment",
    )
    parser.add_argument(
        "--participant-dir",
        type=Path,
        help="Also write each selected task's slice of the participant release there, "
        "for the parity agent",
    )
    args = parser.parse_args()

    try:
        adapter = TrialAgentBenchAdapter(
            args.output_dir,
            overwrite=args.overwrite,
            limit=args.limit,
            task_ids=args.task_ids,
            split=args.split,
            participant_dir=args.participant_dir,
        )
        adapter.run()
    except (AdapterError, OSError) as error:  # OSError: file reads and writes
        raise SystemExit(f"error: {error}") from None


if __name__ == "__main__":
    main()
