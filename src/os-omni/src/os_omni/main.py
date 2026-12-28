"""CLI for generating OS-Omni Harbor tasks."""

import argparse
from pathlib import Path

from .adapter import OSOmniAdapter

DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets/os-omni"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace selected tasks; use a separate directory if it contains other tasks",
    )
    parser.add_argument("--task-ids", nargs="+")
    parser.add_argument(
        "--source-dir",
        type=Path,
        help="Upstream Git repository containing the pinned revision",
    )
    parser.add_argument("--split", choices=["linux", "parity"], default="linux")
    parser.add_argument(
        "--oracle-dir",
        type=Path,
        help="Extra reference Python scripts named <sanitized-task-id>.py",
    )
    parser.add_argument("--require-oracles", action="store_true")
    parser.add_argument(
        "--setup-cache-dir",
        type=Path,
        help="Directory of verified setup files named by URL basename",
    )
    args = parser.parse_args()
    try:
        report = OSOmniAdapter(**vars(args)).run()
    except (ValueError, FileExistsError) as exc:
        parser.error(str(exc))
    print(
        f"Generated {report['generated_tasks']} tasks; {report['oracle_available']} have reference scripts."
    )


if __name__ == "__main__":
    main()
