"""Generate Harbor tasks from TimeMachine-bench.

uv run timemachine-bench --output-dir datasets/timemachine-bench
uv run timemachine-bench --output-dir datasets/timemachine-bench-parity --split parity
uv run timemachine-bench --output-dir datasets/timemachine-bench-random --split random
"""

import argparse
from pathlib import Path

from .adapter import TimeMachineBenchAdapter


def _datasets_root() -> Path:
    """<repo>/datasets when run from a checkout of the adapters repository
    (this file is <repo>/src/timemachine-bench/src/timemachine_bench/main.py),
    else ./datasets (for example when the package is installed elsewhere)."""
    here = Path(__file__).resolve()
    if len(here.parents) > 4:
        repo = here.parents[4]
        if (repo / "src" / "timemachine-bench" / "pyproject.toml").is_file():
            return repo / "datasets"
    return Path.cwd() / "datasets"


# Default output dir: <datasets>/<adapter_id> for the Verified split,
# <datasets>/<adapter_id>-<split> for the others.
DEFAULT_OUTPUT_DIR = _datasets_root() / "timemachine-bench"


def default_output_dir(split: str) -> Path:
    if split == "verified":
        return DEFAULT_OUTPUT_DIR
    return DEFAULT_OUTPUT_DIR.with_name(f"timemachine-bench-{split}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory to write generated tasks (default: datasets/timemachine-bench at the "
        "repository root, or datasets/timemachine-bench-<split> for the other splits)",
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
        help="Only generate these task IDs (e.g. brmc__shortbus, or the upstream name brmc/shortbus)",
    )
    parser.add_argument(
        "--split",
        choices=["verified", "parity", "random", "full"],
        default="verified",
        help="'verified': all 100 records of the Verified split (default); "
        "'parity': the 10-task parity subset of Verified; "
        "'random' (100) and 'full' (1,145): splits without gold patches, so their tasks "
        "have no oracle solution and no prec@1",
    )
    parser.add_argument(
        "--jsonl",
        type=Path,
        default=None,
        help="Local copy of the split's upstream file (timemachine-bench-<verified|random|full>"
        ".jsonl). By default the file is downloaded from the pinned upstream commit and its "
        "sha256 is checked.",
    )
    args = parser.parse_args()

    adapter = TimeMachineBenchAdapter(
        args.output_dir or default_output_dir(args.split),
        overwrite=args.overwrite,
        limit=args.limit,
        task_ids=args.task_ids,
        split=args.split,
        jsonl_path=args.jsonl,
    )

    adapter.run()


if __name__ == "__main__":
    main()
