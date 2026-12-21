"""Command-line entry point for the OlymMATH adapter."""
import argparse
from pathlib import Path

from olymmath.adapter import OlymMathAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("datasets/olymmath"))
    parser.add_argument("--upstream-dir", type=Path, help="Local copy of the pinned OlymMATH upstream")
    parser.add_argument("--split", choices=("full", "parity"), default="full")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--task-ids", nargs="+")
    args = parser.parse_args()
    try:
        generated, skipped = OlymMathAdapter(args.output_dir, args.upstream_dir).run(
            split=args.split, task_ids=args.task_ids, limit=args.limit, overwrite=args.overwrite,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"OlymMATH: {generated} generated, {skipped} skipped")


if __name__ == "__main__":
    main()
