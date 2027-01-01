"""Offline SWE-bench Verified test-command and directive helpers for RealSWE.

RealSWE's 121 SWE-bench Verified tasks span exactly 10 Python repositories
(astropy, django, matplotlib, seaborn, xarray, pylint, pytest, scikit-learn,
sphinx, sympy). Keeping the repo-to-command and patch-directive logic pure
stdlib lets task generation and container verification run 100% offline with
no PyPI fetches at verification time.
"""

from __future__ import annotations

import re
import shlex
from textwrap import dedent

# Repo -> (default test_cmd, log_parser_name, optional eval_commands)
VERIFIED_REPO_SPECS: dict[str, dict] = {
    "astropy/astropy": {
        "test_cmd": "pytest -rA",
        "log_parser": "pytest",
        "eval_commands": [],
    },
    "django/django": {
        "test_cmd": "./tests/runtests.py --verbosity 2 --settings=test_sqlite --parallel 1",
        "log_parser": "django",
        "eval_commands": [],
    },
    "matplotlib/matplotlib": {
        "test_cmd": "pytest -rA",
        "log_parser": "pytest",
        "eval_commands": [],
    },
    "mwaskom/seaborn": {
        "test_cmd": "pytest --no-header -rA",
        "log_parser": "pytest",
        "eval_commands": [],
    },
    "pydata/xarray": {
        "test_cmd": "pytest -rA",
        "log_parser": "pytest",
        "eval_commands": [],
    },
    "pylint-dev/pylint": {
        "test_cmd": "pytest -rA",
        "log_parser": "pytest",
        "eval_commands": [],
    },
    "pytest-dev/pytest": {
        "test_cmd": "pytest -rA",
        "log_parser": "pytest",
        "eval_commands": [],
    },
    "scikit-learn/scikit-learn": {
        "test_cmd": "pytest -rA",
        "log_parser": "pytest",
        "eval_commands": [],
    },
    "sphinx-doc/sphinx": {
        "test_cmd": "pytest -rA",
        "log_parser": "pytest",
        "eval_commands": [],
    },
    "sympy/sympy": {
        "test_cmd": "PYTHONWARNINGS='ignore::UserWarning,ignore::SyntaxWarning' bin/test -C --verbose",
        "log_parser": "sympy",
        "eval_commands": [],
    },
}

_NON_TEST_EXTS = (
    ".json", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".csv", ".txt", ".md",
    ".rst", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".xml", ".html", ".css",
    ".js", ".lock", ".patch", ".diff",
)


def extract_patch_paths(test_patch: str) -> tuple[list[str], list[str]]:
    """Return (tracked_preimage_paths, all_touched_paths) from a unified diff."""
    preimage = [
        p
        for p in re.findall(r"^--- a/(.*)$", test_patch, re.MULTILINE)
        if p != "/dev/null"
    ]
    postimage = [
        p
        for p in re.findall(r"^\+\+\+ b/(.*)$", test_patch, re.MULTILINE)
        if p != "/dev/null"
    ]
    tracked = list(dict.fromkeys(preimage))
    all_paths = list(dict.fromkeys(preimage + postimage))
    return tracked, all_paths


def get_test_directives(repo: str, test_patch: str) -> list[str]:
    """Derive test command arguments from `test_patch` (mirrors swebench)."""
    diff_paths = re.findall(r"diff --git a/.* b/(.*)", test_patch)
    if not diff_paths:
        _, diff_paths = extract_patch_paths(test_patch)
    directives = [
        p for p in dict.fromkeys(diff_paths) if not p.lower().endswith(_NON_TEST_EXTS)
    ]
    if repo == "django/django":
        out: list[str] = []
        for p in directives:
            if p.startswith("tests/"):
                p = p[len("tests/"):]
            if p.endswith(".py"):
                p = p[:-3]
            mod = p.replace("/", ".")
            if mod.endswith(".__init__"):
                mod = mod[: -len(".__init__")]
            if mod:
                out.append(mod)
        return out
    return directives


def repo_spec_for(repo: str) -> dict:
    """Return Verified repo spec, failing loudly on unsupported repos."""
    if repo not in VERIFIED_REPO_SPECS:
        raise ValueError(f"unsupported SWE-bench Verified repo: {repo!r}")
    return VERIFIED_REPO_SPECS[repo]


def build_verified_test_sh(spec: dict) -> str:
    """Render a self-contained offline tests/test.sh for a Verified task.

    Contract:
      - Clears stale reward.txt/reward.json (never pre-seeds 0).
      - Resets test-patch files to base_commit (preserving new agent files).
      - Applies /tests/test_patch.diff (exits non-zero without reward on infra error).
      - Runs the repo test command (allowing non-zero test exit via `|| true`).
      - Invokes /tests/verify.py, which parses raw output offline, writes
        reward.json + reward.txt atomically, and propagates any verifier crash.
    """
    repo = spec["repo"]
    base_commit = spec["base_commit"]
    test_patch = spec.get("test_patch") or ""
    rsplit = repo_spec_for(repo)
    test_cmd = rsplit["test_cmd"]
    eval_cmds = rsplit.get("eval_commands") or []

    tracked, all_paths = extract_patch_paths(test_patch)
    directives = get_test_directives(repo, test_patch)

    quoted_tracked = " ".join(shlex.quote(p) for p in tracked)
    quoted_all = " ".join(shlex.quote(p) for p in all_paths)
    quoted_directives = " ".join(shlex.quote(d) for d in directives)

    reset_cmd = (
        f"git checkout {shlex.quote(base_commit)} -- {quoted_tracked}"
        if quoted_tracked
        else ":"
    )
    cleanup_block = (
        dedent(
            f"""\
            for path in {quoted_all}; do
                if [ -e "$path" ] && ! git ls-files --error-unmatch -- "$path" >/dev/null 2>&1; then
                    rm -rf -- "$path"
                fi
            done"""
        )
        if quoted_all
        else ":"
    )
    setup_block = "\n".join(eval_cmds) if eval_cmds else ":"

    return f"""#!/bin/bash
set -euo pipefail

LOG_DIR="${{HARBOR_LOG_DIR:-/logs/verifier}}"  # default: /logs/verifier/reward.txt
mkdir -p "$LOG_DIR"
# Clear stale reward files; never pre-seed 0 or mask verifier infra crashes.
rm -f "$LOG_DIR/reward.txt" "$LOG_DIR/reward.json"

cd /testbed
if [ -f /opt/miniconda3/bin/activate ]; then
    set +u
    source /opt/miniconda3/bin/activate
    conda activate testbed
    set -u
fi

{setup_block}

# Reset only files touched by the hidden test patch (preserving agent edits).
{reset_cmd}
{cleanup_block}

# Apply hidden test patch; failure here is a verifier infra error (non-zero, no reward).
git apply --check /tests/test_patch.diff
git apply /tests/test_patch.diff

RAW_LOG="$LOG_DIR/raw-test-output.txt"
set +e
{test_cmd} {quoted_directives} > "$RAW_LOG" 2>&1
TEST_RC=$?
set -e

# Restore hidden test files back to base_commit.
{reset_cmd}
{cleanup_block}

echo "realswe: test runner exited with code $TEST_RC"
python3 /tests/verify.py 2>&1 | tee "$LOG_DIR/verify-output.txt"
"""
