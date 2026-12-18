"""Generate Harbor tasks for VeriContest ProofGen.

Run from src/vericontest/:

    uv run vericontest --output-dir ../../datasets/vericontest            # all 1,006 problems
    uv run vericontest --split parity --output-dir /tmp/vericontest-lite  # 300-problem Lite subset

By default the VeriContest repository is cloned at the pinned commit. Pass
--source to use an existing checkout instead; it must be at the same commit,
because the instructions are built from it while the task images (and the
verifier's copy of each code_spec.rs) check out the pinned commit.
"""

from __future__ import annotations

import argparse
import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

from .adapter import SPLITS, UPSTREAM_COMMIT, UPSTREAM_REPO, VeriContestAdapter

# Default output dir: <repo>/datasets/vericontest
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[4] / "datasets" / "vericontest"


def _git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def clone_upstream(dest: Path, commit: str) -> None:
    logging.info("Cloning %s at %s ...", UPSTREAM_REPO, commit[:12])
    _git("clone", "--quiet", "--filter=blob:none", "--no-checkout", UPSTREAM_REPO, str(dest))
    _git("checkout", "--quiet", commit, cwd=dest)


def check_commit(source: Path, commit: str, allow_other: bool) -> None:
    try:
        head = _git("rev-parse", "HEAD", cwd=source)
    except (subprocess.CalledProcessError, FileNotFoundError):
        head = None
    if head == commit:
        return
    msg = f"--source is at {head or 'an unknown commit'}, but the tasks pin {commit}"
    if not allow_other:
        raise SystemExit(f"{msg}. Check out that commit, or pass --allow-other-commit together with --upstream-commit.")
    logging.warning(msg)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks for VeriContest ProofGen")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write generated tasks",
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
        help="Only generate these tasks (upstream ids such as leetcode/lc1 or cf1036D, or Harbor task names)",
    )
    parser.add_argument(
        "--split",
        choices=SPLITS,
        default="full",
        help="full (1,006 problems), lite or parity (the 300-problem VeriContest Lite), leetcode, codeforces",
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help="Existing VeriContest checkout (default: clone the pinned commit into a temporary directory)",
    )
    parser.add_argument(
        "--upstream-commit",
        default=UPSTREAM_COMMIT,
        help="VeriContest commit the generated tasks pin (default: %(default)s)",
    )
    parser.add_argument(
        "--allow-other-commit",
        action="store_true",
        help="Allow --source to be at a commit other than --upstream-commit",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    tmp_dir: Path | None = None
    try:
        if args.source is None:
            tmp_dir = Path(tempfile.mkdtemp(prefix="vericontest-"))
            source = tmp_dir / "VeriContest"
            clone_upstream(source, args.upstream_commit)
        else:
            source = args.source.resolve()
            check_commit(source, args.upstream_commit, args.allow_other_commit)

        adapter = VeriContestAdapter(
            args.output_dir,
            limit=args.limit,
            overwrite=args.overwrite,
            task_ids=args.task_ids,
            source_dir=source,
            split=args.split,
            upstream_commit=args.upstream_commit,
        )
        adapter.run()
    finally:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
