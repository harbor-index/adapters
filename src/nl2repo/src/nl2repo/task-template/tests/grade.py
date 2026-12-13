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


def _remove_package_files(root: Path) -> None:
    for path in list(root.rglob("*")):
        if path.is_file() and path.name in PACKAGE_FILES:
            path.unlink(missing_ok=True)


def _remove_test_paths(root: Path, relative_paths: list[str]) -> None:
    for relative in relative_paths:
        target = root / relative
        if target.is_dir():
            shutil.rmtree(target)
        elif target.is_symlink() or target.exists():
            target.unlink()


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
                dest.unlink()
            dest.symlink_to(path.readlink())
        else:
            shutil.copy2(path, dest)


def _user_exists(name: str) -> bool:
    try:
        pwd.getpwnam(name)
    except KeyError:
        return False
    return True


def _run_command(command: str, user: str | None) -> str:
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
    print(f"$ {command}" + (f"  (user={user})" if user else ""))
    print(output)
    return output


def _passed_count(commands: list[str]) -> int:
    # The published image runs its own pytest as `nonroot`. Root bypasses
    # permission checks, so os.access tests fail if pytest stays root.
    grade_as_nonroot = _user_exists("nonroot")
    passed = 0
    for command in commands:
        user = None
        if grade_as_nonroot and "pytest" in command.lower():
            subprocess.run(
                ["chown", "-R", "nonroot:nonroot", str(WORKSPACE)],
                check=False,
            )
            user = "nonroot"
        output = _run_command(command, user)
        if "pytest" not in command.lower():
            continue
        for line in output.splitlines():
            match = re.search(r"(\d+) passed", line)
            if match:
                passed += int(match.group(1))
    return passed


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

    total = int(meta.get("test_case_count") or 0)
    passed = _passed_count(list(meta.get("commands") or []))
    reward = 0.0 if total <= 0 else min(passed / total, 1.0)
    REWARD.write_text(f"{reward:.6f}\n")
    print(f"passed={passed} total={total} reward={reward:.6f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
