#!/usr/bin/env python3
"""Score one NL2Repo task the way the upstream post-processor does.

The eval image ships the hidden tests and packaging metadata. The agent
container starts with those files removed. This script deletes any tests or
packaging files the agent wrote, restores the hidden copies, runs the
upstream command list, and records passed/test_case_count.
"""

from __future__ import annotations

import json
import pwd
import re
import shutil
import subprocess
from pathlib import Path

WORKSPACE = Path("/workspace")
TESTS = Path("/tests")
REWARD = Path("/logs/verifier/reward.txt")

# Same filenames the upstream post-processor strips before grading.
PACKAGE_FILES = {
    "setup.py",
    "pyproject.toml",
    "setup.cfg",
    "requirements.txt",
    "requirements-dev.txt",
    "requirements-test.txt",
    "tox.ini",
    "pytest.ini",
    "poetry.lock",
    "Pipfile",
    "Pipfile.lock",
    "environment.yml",
    "conda-env.yaml",
    "manifest.in",
    "MANIFEST.in",
}


def _unlink(path: Path) -> None:
    # Path.unlink(missing_ok=...) needs Python 3.8. Some eval images are older.
    try:
        path.unlink()
    except FileNotFoundError:
        return


def _remove_package_files(root: Path) -> None:
    for path in list(root.rglob("*")):
        if path.is_file() and path.name in PACKAGE_FILES:
            _unlink(path)


def _remove_test_paths(root: Path, relative_paths: list[str]) -> None:
    for relative in relative_paths:
        target = root / relative
        if target.is_dir():
            shutil.rmtree(target)
        elif target.is_symlink() or target.exists():
            _unlink(target)


def _restore_hidden(hidden: Path, root: Path) -> None:
    if not hidden.is_dir():
        return
    for path in hidden.rglob("*"):
        relative = path.relative_to(hidden)
        dest = root / relative
        if path.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            if dest.is_symlink() or dest.exists():
                _unlink(dest)
            dest.symlink_to(path.readlink())
        else:
            shutil.copy2(path, dest)


def _user_exists(name: str) -> bool:
    try:
        pwd.getpwnam(name)
    except KeyError:
        return False
    return True


def _run_command(command: str, user: str | None) -> tuple[str, int]:
    if user:
        argv = ["su", "-s", "/bin/bash", user, "-c", command]
    else:
        argv = ["bash", "-lc", command]
    completed = subprocess.run(
        argv,
        cwd=WORKSPACE,
        text=True,
        capture_output=True,
    )
    output = f"{completed.stdout or ''}\n{completed.stderr or ''}"
    print(f"$ {command}" + (f"  (user={user})" if user else "") + f"  (exit={completed.returncode})")
    print(output)
    return output, completed.returncode


def reward_for_counts(passed: int, total: int, pytest_exit_codes: list[int]) -> float:
    """Upstream success rate, passed / test_case_count.

    Pytest exit 0 is a finished run (skips stay in the denominator). Exit 1 is
    a finished run with failures. Any other exit means pytest did not finish,
    so a partial "N passed" line is not promoted to 1.0.
    """
    if total <= 0:
        return 0.0
    reward = min(passed / float(total), 1.0)
    unfinished = any(code not in (0, 1) for code in pytest_exit_codes)
    if unfinished:
        reward = min(reward, (total - 1) / float(total))
    return reward


def _restore_baseline(baseline: Path, root: Path) -> None:
    """Put the image's packaging files back after the agent copies are removed.

    Upstream deletes those filenames from the agent workspace, then copies the
    workspace onto the eval image. Files the agent did not ship stay in the
    image. Tests such as autopep8's config-path check read those copies.
    """
    if not baseline.is_dir():
        return
    for path in baseline.rglob("*"):
        if not path.is_file() and not path.is_symlink():
            continue
        dest = root / path.relative_to(baseline)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            if dest.is_symlink() or dest.exists():
                _unlink(dest)
            dest.symlink_to(path.readlink())
        else:
            shutil.copy2(path, dest)


def _pytest_totals(output: str) -> dict[str, int]:
    totals = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    patterns = {
        "passed": r"(\d+) passed",
        "failed": r"(\d+) failed",
        "errors": r"(\d+) errors?",
        "skipped": r"(\d+) skipped",
    }
    for line in output.splitlines():
        # "N passed, M skipped in 1.2s" is the pytest summary. Counting
        # failed/skipped/errors on every line picks up test names and logs.
        summary = " in " in line and any(
            token in line for token in ("passed", "failed", "skipped", "error")
        )
        for key, pattern in patterns.items():
            match = re.search(pattern, line)
            if not match:
                continue
            if key == "passed" or summary:
                totals[key] += int(match.group(1))
    return totals


def _grade(commands: list[str]) -> tuple[dict[str, int], list[int]]:
    # The published image runs its own pytest as `nonroot`. Root bypasses
    # permission checks, so os.access tests fail if pytest stays root.
    grade_as_nonroot = _user_exists("nonroot")
    totals = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    exit_codes: list[int] = []
    for command in commands:
        user = None
        if grade_as_nonroot and "pytest" in command.lower():
            subprocess.run(
                ["chown", "-R", "nonroot:nonroot", str(WORKSPACE)],
                check=False,
            )
            user = "nonroot"
        output, returncode = _run_command(command, user)
        if "pytest" not in command.lower():
            continue
        exit_codes.append(returncode)
        counted = _pytest_totals(output)
        for key in totals:
            totals[key] += counted[key]
    return totals, exit_codes


def main() -> int:
    REWARD.parent.mkdir(parents=True, exist_ok=True)
    meta_path = TESTS / "meta.json"
    if not meta_path.is_file():
        REWARD.write_text("0\n")
        print(f"missing {meta_path}", flush=True)
        return 1

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    _remove_package_files(WORKSPACE)
    _remove_test_paths(WORKSPACE, list(meta.get("test_files") or []))
    _restore_hidden(TESTS / "hidden", WORKSPACE)
    _restore_baseline(TESTS / "baseline", WORKSPACE)

    total = int(meta.get("test_case_count") or 0)
    totals, exit_codes = _grade(list(meta.get("commands") or []))
    passed = totals["passed"]
    reward = reward_for_counts(passed, total, exit_codes)
    REWARD.write_text(f"{reward:.6f}\n")
    print(
        "passed={passed} failed={failed} errors={errors} skipped={skipped} "
        "total={total} pytest_exit={exits} reward={reward:.6f}".format(
            passed=passed,
            failed=totals["failed"],
            errors=totals["errors"],
            skipped=totals["skipped"],
            total=total,
            exits=",".join(str(code) for code in exit_codes),
            reward=reward,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
