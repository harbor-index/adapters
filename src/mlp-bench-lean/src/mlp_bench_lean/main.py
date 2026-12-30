import argparse
import json
import os
from pathlib import Path

from .adapter import MLPBenchLeanAdapter


def main():
    parser = argparse.ArgumentParser(
        description="Generate MLP-Bench Lean tasks from the pinned MLP-Bench release.",
        epilog=(
            "Generated tasks include third-party text and reference proofs. "
            "Check BENCHMARK-LICENSE, ATTRIBUTION.json and source permissions "
            "before sharing tasks or logs."
        ),
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=os.getenv("MLP_BENCH_SOURCE"),
        help="Use a local MLP-Bench checkout or MLP_BENCH_SOURCE. Otherwise fetch the pinned files from GitHub.",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--task-ids", nargs="+", metavar="ID")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    ids = (
        [key for item in args.task_ids for key in item.split(",")]
        if args.task_ids
        else None
    )
    try:
        manifest = MLPBenchLeanAdapter(
            args.source, args.output_dir, ids, args.limit, args.overwrite
        ).run()
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
