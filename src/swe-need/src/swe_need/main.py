"""Convert SWE-Need into Harbor tasks."""

import argparse
from http.client import HTTPException
from pathlib import Path
from subprocess import SubprocessError
from tarfile import TarError

from .adapter import DEFAULT_OUTPUT, SweNeedAdapter


def parity_ids(path: Path, output: Path) -> list[str]:
    tags = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not tags or any("," in tag for tag in tags):
        raise ValueError("Expected one task ID per line in a nonempty file")
    # Harbor discovers every task in the directory, including leftovers from earlier runs.
    if output.is_dir():
        source = path.resolve()
        for child in output.iterdir():
            if child.name not in tags and (child / "task.toml").is_file():
                raise ValueError(f"Task outside the parity list: {child}. Use a separate --output-dir.")
            if child.name in tags and source.is_relative_to(child.resolve()):
                raise ValueError("Keep the parity list outside the tasks to be replaced")
    return tags


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path, help="Defaults to datasets/swe-need or datasets/swe-need-parity"
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path(".cache/swe-need"),
        help="Trusted cache. Missing base archives require Git downloads even with local inputs.",
    )
    parser.add_argument("--task-ids", nargs="+", help="Task IDs separated by spaces or commas")
    parser.add_argument("--limit", type=int, help="Generate only the first N selected tasks")
    parser.add_argument("--overwrite", action="store_true", help="Replace matching tasks from this release")
    parser.add_argument("--parquet", type=Path, help="Local pinned test split")
    parser.add_argument("--upstream", type=Path, help="Local pinned SWE-Need sources")
    parser.add_argument(
        "--split",
        choices=("full", "parity"),
        default="full",
        help="Generate the full release or the ten-task parity subset",
    )
    parser.add_argument("--parity-ids", type=Path, help="Use a custom parity list with one task ID per line")
    args = parser.parse_args(argv)

    parity = args.split == "parity"
    if parity and (args.task_ids or args.limit is not None):
        parser.error("Do not combine --split parity with --task-ids or --limit")
    if args.parity_ids and not parity:
        parser.error("--parity-ids requires --split parity")

    output = args.output_dir or (DEFAULT_OUTPUT.with_name("swe-need-parity") if parity else DEFAULT_OUTPUT)
    try:
        ids = args.task_ids
        if parity:
            ids = parity_ids(args.parity_ids or Path(__file__).with_name("parity.txt"), output)
        adapter = SweNeedAdapter(
            args.cache_dir,
            args.parquet,
            args.upstream,
            output_dir=output,
            task_ids=ids,
            limit=args.limit,
            overwrite=args.overwrite,
        )
        adapter.run()
    except (ValueError, OSError, HTTPException, SubprocessError, TarError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
