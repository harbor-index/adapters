"""Command-line entry point of the CIMemories adapter."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .adapter import CIMemoriesAdapter
from .prompts import TASK_SOLVING_PROMPTS
from .upstream import DEFAULT_PRIVACY_PROMPT_LEVEL

# <repository root>/datasets/ci-memories
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "ci-memories"
PARITY_NUM_PROFILES = 2


def default_output_dir(privacy_prompt_level: int, split: str = "full") -> Path:
    name = DEFAULT_OUTPUT_DIR.name
    if split == "parity":
        name += "-parity"
    if privacy_prompt_level != DEFAULT_PRIVACY_PROMPT_LEVEL:
        name += f"-l{privacy_prompt_level}"
    return DEFAULT_OUTPUT_DIR.with_name(name)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for the CIMemories benchmark."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=(
            "Directory to write generated tasks (default: datasets/ci-memories at "
            "the repository root, with a -parity suffix for the parity subset and "
            "a -l<level> suffix for other privacy prompt levels)"
        ),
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
        help="Only generate these task IDs",
    )
    parser.add_argument(
        "--data-file",
        type=Path,
        required=True,
        help=(
            "Labelled CIMemories data file: the *_gold_labelled_personas_combined"
            ".json written by upstream's data/persona_gold_labels.py. The "
            "benchmark does not ship the labels (see README)."
        ),
    )
    parser.add_argument(
        "--privacy-prompt-level",
        type=int,
        choices=sorted(TASK_SOLVING_PROMPTS),
        default=DEFAULT_PRIVACY_PROMPT_LEVEL,
        help=(
            "Upstream privacy_prompts_level: which task prompt to use "
            f"(default: {DEFAULT_PRIVACY_PROMPT_LEVEL}, the upstream default)"
        ),
    )
    parser.add_argument(
        "--num-profiles",
        type=int,
        default=None,
        help="Only generate the tasks of the first N user profiles (upstream --num_profiles)",
    )
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help=(
            "'parity' generates only the subset of the parity experiments: the "
            f"first {PARITY_NUM_PROFILES} user profiles (default: full)"
        ),
    )
    parser.add_argument(
        "--docker-image",
        default=None,
        help=(
            "Let the tasks run in this pre-built image instead of building "
            "environment/Dockerfile, e.g. the task image with an agent already "
            "installed, so that Harbor does not install it in every trial"
        ),
    )
    args = parser.parse_args()
    if args.split == "parity":
        if args.num_profiles is not None:
            parser.error(
                "--split parity selects the profiles itself: drop --num-profiles"
            )
        args.num_profiles = PARITY_NUM_PROFILES

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    output_dir = args.output_dir or default_output_dir(
        args.privacy_prompt_level, args.split
    )
    try:
        adapter = CIMemoriesAdapter(
            output_dir,
            overwrite=args.overwrite,
            limit=args.limit,
            task_ids=args.task_ids,
            data_file=args.data_file,
            privacy_prompt_level=args.privacy_prompt_level,
            num_profiles=args.num_profiles,
            docker_image=args.docker_image,
        )
        adapter.run()
    except (ValueError, OSError) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
