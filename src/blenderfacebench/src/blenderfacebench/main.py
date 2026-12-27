"""Generate Harbor tasks for the 120 ICT, FLAME and MPFB identities in BlenderFaceBench v1.2."""

import argparse
import os
from pathlib import Path

from .adapter import BlenderFaceBenchAdapter

# Default output dir: <repo>/datasets/<adapter_id>
DEFAULT_OUTPUT_DIR = (
    Path(__file__).resolve().parents[4] / "datasets" / "blenderfacebench"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-path",
        type=Path,
        default=os.getenv("BFB_ROOT"),
        help="Original checkout containing scripts/build_tasks.py (or set BFB_ROOT)",
    )
    parser.add_argument(
        "--data",
        type=Path,
        help="fetch --with-private --subset ict --subset flame --subset mpfb output (default: REPO/data)",
    )
    parser.add_argument(
        "--init-dir",
        type=Path,
        help="Mean faces for the 120 supported identities (default: REPO/init-mean-face)",
    )
    parser.add_argument(
        "--split",
        choices=("default", "easy", "parity"),
        default="default",
        help="Empty scene, ICT mean face, or the 10-task easy ICT subset",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Private output directory (default: datasets/blenderfacebench[-SPLIT])",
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
        "--prebuilt-runtime",
        action="store_true",
        help="Use local dependency-only images from scripts/build_runtime.py",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Upstream IDs or generated directory names, e.g. ict_000 ict_001",
    )
    args = parser.parse_args()

    if args.repo_path is None:
        parser.error(
            "Pass --repo-path or set BFB_ROOT to the BlenderFaceBench checkout"
        )
    if args.output_dir is None:
        suffix = "" if args.split == "default" else "-" + args.split
        args.output_dir = DEFAULT_OUTPUT_DIR.with_name(DEFAULT_OUTPUT_DIR.name + suffix)
    try:
        BlenderFaceBenchAdapter(**vars(args)).run()
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
