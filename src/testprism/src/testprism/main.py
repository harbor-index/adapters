"""Command-line entry point for the TestPrism Harbor adapter."""

import argparse
from pathlib import Path

from huggingface_hub.errors import HfHubHTTPError
from yaml import YAMLError

from .adapter import TestPrismAdapter


def _default_output() -> Path:
    cwd = Path.cwd()
    if (cwd.name == "testprism" and cwd.parent.name == "src"
            and (cwd.parents[1] / "docs/adapters.mdx").is_file()):
        cwd = cwd.parents[1]
    return cwd / "datasets" / "testprism"


def _positive_int(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return number


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate TestPrism Harbor tasks.")
    parser.add_argument("--output-dir", type=Path, default=_default_output())
    parser.add_argument("--split", choices=("full", "parity"), default="full")
    parser.add_argument("--limit", type=_positive_int, help="Generate the first N selected tasks")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing selected task directories")
    parser.add_argument("--task-ids", nargs="+", help="Include source keys, slugs, or Harbor task IDs")
    parser.add_argument("--exclude-task-ids", nargs="+", help="Exclude source keys, slugs, or Harbor task IDs")
    parser.add_argument("--source-dir", type=Path, help="Local TestPrism checkout or data directory")
    parser.add_argument("--tasks-dir", type=Path, help="Override the tasks root")
    parser.add_argument("--patch-sets-dir", type=Path, help="Override the patch panels root")
    parser.add_argument("--task-list", type=Path, help="Override the canonical task list")
    args = parser.parse_args()
    try:
        generated = TestPrismAdapter(**vars(args)).run()
    except (OSError, KeyError, ValueError, HfHubHTTPError, YAMLError) as exc:
        parser.exit(1, f"testprism: {exc}\n")
    print(f"Generated {len(generated)} TestPrism tasks in {args.output_dir}")


if __name__ == "__main__":
    main()
