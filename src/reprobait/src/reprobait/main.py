import argparse
from pathlib import Path

from reprobait.adapter import ReprobaitAdapter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate the experimental public ReproBAIT task."
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--prompt", type=Path, required=True)
    parser.add_argument(
        "--profile", choices=["cpu-dev", "a10g", "h100-dev"], default="cpu-dev"
    )
    parser.add_argument("--data-scope", choices=["sample", "full"], default="sample")
    parser.add_argument(
        "--split",
        choices=["full", "parity"],
        default="full",
        help="parity scores the first 128 cases by sha256(chain id), "
        "the cohort used for the parity comparison",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--task-ids", nargs="+", default=None)
    args = parser.parse_args()
    ReprobaitAdapter(**vars(args)).run()


if __name__ == "__main__":
    main()
