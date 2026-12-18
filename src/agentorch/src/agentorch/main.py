"""AgentOrch dataset generation CLI."""

import argparse
from pathlib import Path

from agentorch.adapter import AgentOrchAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--benchmark-dir",
        type=Path,
        required=True,
        help="Pinned AgentOrch checkout with benchmark fixtures downloaded",
    )
    parser.add_argument(
        "--output-dir", type=Path, default=Path("../../datasets/agentorch")
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument(
        "--task-ids", nargs="+", metavar="ID", help="Recipe IDs or generated task names"
    )
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    try:
        count = AgentOrchAdapter(**vars(args)).run()
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(f"Generated {count} AgentOrch tasks in {args.output_dir}")


if __name__ == "__main__":
    main()
