"""CLI for the Windows KiCad subset of Agents' Last Exam."""

import argparse
from pathlib import Path

from .adapter import NAV, PCB, AgentsLastExamAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--task-ids", nargs="+", choices=[PCB, NAV])
    parser.add_argument(
        "--reference-dir",
        type=Path,
        help="Stage approved Navswitch files in tests/; keep the resulting task private",
    )
    parser.add_argument(
        "--oracle-dir",
        type=Path,
        help="Replay local outputs under <task-id>/base/output instead of building the PCB",
    )
    images = parser.add_mutually_exclusive_group()
    images.add_argument(
        "--image",
        help="Provider image ID (default: ALE snapshot name); configure Cua Cloud pools separately",
    )
    images.add_argument(
        "--container-base", help="Windows base image for non-GUI verifier replay only"
    )
    args = parser.parse_args()
    try:
        for path in AgentsLastExamAdapter(**vars(args)).run():
            print(path)
    except (ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
