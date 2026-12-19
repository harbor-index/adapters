#!/usr/bin/env python3
"""CLI entry point: fetch the pinned upstream corpus and generate Harbor task directories."""

from __future__ import annotations

import argparse
import hashlib
import logging
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from vimgolf_gym.adapter import VimgolfGymAdapter
else:
    from .adapter import VimgolfGymAdapter

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

# Pinned upstream corpus: dataset revision and the archive's digest at that revision.
CORPUS_REVISION = "5263d1e9df48f0da07c142818dd27363de232823"
CORPUS_URL = (
    "https://huggingface.co/datasets/James4Ever0/vimgolf_challenges_and_solutions/"
    f"resolve/{CORPUS_REVISION}/challenges.zip"
)
CORPUS_SHA256 = "dfbb51debdf2e21750969b7a71306e30f0ba411a5ee2499f467e5950e93431c2"

DEFAULT_OUTPUT_DIR = Path("datasets/vimgolf-gym")


def download_corpus(destination: Path) -> Path:
    """Download and unpack the pinned corpus archive, refusing any other content."""
    archive_path = destination / "challenges.zip"
    logger.info("Downloading corpus revision %s", CORPUS_REVISION)
    with urllib.request.urlopen(CORPUS_URL) as response:
        archive_bytes = response.read()

    digest = hashlib.sha256(archive_bytes).hexdigest()
    if digest != CORPUS_SHA256:
        raise ValueError(
            f"corpus archive digest {digest} does not match the pinned {CORPUS_SHA256}"
        )
    archive_path.write_bytes(archive_bytes)

    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(destination)
    challenges_dir = destination / "challenges"
    if not challenges_dir.is_dir():
        raise ValueError(f"corpus archive did not contain a challenges directory")
    return challenges_dir


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--limit", type=int, default=None, help="generate at most N tasks")
    parser.add_argument("--overwrite", action="store_true", help="replace existing task dirs")
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="generate only these task ids (challenge id, with or without the org prefix)",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="'parity' generates the documented parity subset",
    )
    parser.add_argument(
        "--challenges-dir",
        type=Path,
        default=None,
        help="use an already unpacked corpus instead of downloading it",
    )
    args = parser.parse_args()

    def generate(challenges_dir: Path) -> int:
        adapter = VimgolfGymAdapter(
            output_dir=args.output_dir,
            challenges_dir=challenges_dir,
            overwrite=args.overwrite,
            limit=args.limit,
            task_ids=args.task_ids,
            split=args.split,
        )
        return adapter.run()

    if args.challenges_dir is not None:
        written = generate(args.challenges_dir)
    else:
        with tempfile.TemporaryDirectory() as workdir:
            written = generate(download_corpus(Path(workdir)))

    print(f"Generated {written} task(s) in {args.output_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
