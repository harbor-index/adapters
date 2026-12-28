import argparse
from pathlib import Path

from .adapter import RailboundAdapter


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("Railbound_Bench"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--split", choices=["full", "parity"], default="full")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument(
        "--cli", action="store_true", help="Generate a separate standard CLI experiment"
    )
    parser.add_argument("--cli-provider", choices=["openai", "bedrock"])
    args = parser.parse_args()
    if args.cli_provider and not args.cli:
        parser.error("--cli-provider requires --cli")
    ids = [f"eh-{i:04d}" for i in range(1, 201, 10 if args.split == "parity" else 1)]
    if args.task_ids:
        wanted = {v.lower() for item in args.task_ids for v in item.split(",")}
        if wanted - set(ids):
            parser.error("Unknown task IDs for this split")
        ids = [v for v in ids if v in wanted]
    if args.limit is not None and args.limit < 1:
        parser.error("limit must be positive")
    RailboundAdapter(
        args.source,
        args.output_dir,
        ids[: args.limit],
        args.overwrite,
        args.cli,
        args.cli_provider or "openai",
    ).run()


if __name__ == "__main__":
    main()
