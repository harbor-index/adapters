"""Generate RoboWild tasks with optional oracle recordings."""

import argparse
from pathlib import Path

from .adapter import NATIVE, SETUPS, RoboWildAdapter, parity_ids

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "robowild"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export all 341 RoboWild setups by default."
    )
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
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument(
        "--split",
        choices=["full", "parity", "native"],
        help="Export all setups, the proposed parity sample, or only bundled native replays",
    )
    selection.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Only generate these task IDs",
    )
    parser.add_argument(
        "--trajectory",
        type=Path,
        help="Single trajectory file or directory of setup-name.json recordings",
    )
    parser.add_argument(
        "--modal-verifier",
        action="store_true",
        help="Use a CPU handoff container with the host-side live_agent:ModalReplay verifier",
    )
    args = parser.parse_args()

    if args.split and args.limit is not None:
        parser.error("Use --task-ids instead of truncating a benchmark split")
    if args.split:
        if args.split == "native":
            if args.trajectory or args.overwrite:
                parser.error(
                    "Generate the native split in a clean directory without overrides"
                )
            args.task_ids = sorted(NATIVE)
        else:
            args.task_ids = parity_ids() if args.split == "parity" else sorted(SETUPS)

    adapter = RoboWildAdapter(
        args.output_dir,
        trajectory=args.trajectory,
        modal_verifier=args.modal_verifier,
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
    )

    try:
        adapter.run()
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
