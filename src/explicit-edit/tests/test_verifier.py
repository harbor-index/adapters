"""Fault controls for task-template/tests/verify.py.

A damaged verifier fixture must be an infrastructure error (exit 2, no reward file),
never a scored agent miss; every workspace-side problem must score 0, matching
upstream compareExplicitFiles and its harness (which records a comparison error as
a failed trial).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

VERIFY = Path(__file__).parents[1] / "src" / "explicit_edit" / "task-template" / "tests" / "verify.py"

EXPECTED = {
    "untouched.txt": b"leave me alone\n",
    "sample.txt": b"// Keep this comment unchanged.\nnew\r\nline\n",
    "src/a.ts": "export const x = 'é中';".encode(),  # no final newline
}


def write_tree(root: Path, files: dict[str, bytes]) -> Path:
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


@pytest.fixture
def task(tmp_path: Path) -> dict[str, Path]:
    expected = write_tree(tmp_path / "expected", EXPECTED)
    manifest = tmp_path / "expected_manifest.json"
    manifest.write_text(json.dumps({k: hashlib.sha256(v).hexdigest() for k, v in EXPECTED.items()}))
    workspace = write_tree(tmp_path / "workspace", EXPECTED)
    return {"expected": expected, "manifest": manifest, "workspace": workspace, "logs": tmp_path / "logs"}


def run(task: dict[str, Path]) -> tuple[int, str | None, dict | None]:
    result = subprocess.run(
        [sys.executable, str(VERIFY), str(task["workspace"]), str(task["expected"]), str(task["manifest"]), str(task["logs"])],
        capture_output=True,
        text=True,
    )
    logs = task["logs"]
    assert not (logs / "reward.json").exists(), "reward.json must not be written"
    reward = (logs / "reward.txt").read_text().strip() if (logs / "reward.txt").exists() else None
    report = json.loads((logs / "comparison.json").read_text()) if (logs / "comparison.json").exists() else None
    return result.returncode, reward, report


def test_exact_workspace_scores_1(task):
    assert run(task)[:2] == (0, "1")


# ---------------------------------------------------------------- fixture side: exit 2, no reward


def test_missing_expected_dir_is_infra_error(task):
    shutil.rmtree(task["expected"])
    assert run(task)[:2] == (2, None)


def test_empty_expected_dir_with_empty_workspace_is_not_a_pass(task):
    # os.walk would silently yield nothing here; empty-vs-empty must not score 1.
    shutil.rmtree(task["expected"])
    task["expected"].mkdir()
    shutil.rmtree(task["workspace"])
    task["workspace"].mkdir()
    assert run(task)[:2] == (2, None)


def test_corrupted_expected_file_is_infra_error(task):
    (task["expected"] / "sample.txt").write_bytes(b"x")
    assert run(task)[:2] == (2, None)


def test_deleted_expected_file_is_infra_error(task):
    (task["expected"] / "src" / "a.ts").unlink()
    assert run(task)[:2] == (2, None)


def test_missing_manifest_is_infra_error(task):
    task["manifest"].unlink()
    assert run(task)[:2] == (2, None)


def test_symlink_in_expected_is_infra_error(task):
    os.symlink("untouched.txt", task["expected"] / "link")
    assert run(task)[:2] == (2, None)


# ---------------------------------------------------------------- workspace side: scored 0


def test_wrong_file_scores_0(task):
    (task["workspace"] / "sample.txt").write_bytes(b"// Keep this comment unchanged.\nold\r\nline\n")
    code, reward, report = run(task)
    assert (code, reward) == (0, "0")
    assert report["differingFiles"] == ["sample.txt"]


def test_crlf_converted_to_lf_scores_0(task):
    (task["workspace"] / "sample.txt").write_bytes(b"// Keep this comment unchanged.\nnew\nline\n")
    assert run(task)[:2] == (0, "0")


def test_added_final_newline_scores_0_but_eof_diagnostic_true(task):
    (task["workspace"] / "src" / "a.ts").write_bytes(EXPECTED["src/a.ts"] + b"\n")
    code, reward, report = run(task)
    assert (code, reward) == (0, "0")
    assert report["diagnostics"] == {"filesMatchIgnoringEof": True}


def test_deleted_workspace_scores_0(task):
    shutil.rmtree(task["workspace"])
    code, reward, report = run(task)
    assert (code, reward) == (0, "0")
    assert "workspaceError" in report


@pytest.mark.parametrize(
    "mutate, field",
    [
        (lambda w: (w / "extra.txt").write_text("x"), "unexpectedFiles"),
        (lambda w: (w / "empty-dir").mkdir(), "unexpectedFiles"),
        (lambda w: (w / "untouched.txt").unlink(), "missingFiles"),
        (lambda w: os.symlink("untouched.txt", w / "link"), "invalidEntries"),
        (lambda w: os.mkfifo(w / "pipe"), "invalidEntries"),
    ],
    ids=["extra-file", "extra-empty-dir", "missing-file", "symlink", "fifo"],
)
def test_workspace_tree_violations_score_0(task, mutate, field):
    mutate(task["workspace"])
    code, reward, report = run(task)
    assert (code, reward) == (0, "0")
    assert report[field]


def test_fifo_manifest_is_infra_error_without_hanging(task):
    task["manifest"].unlink()
    os.mkfifo(task["manifest"])
    code, reward, _ = run(task)  # would block forever if the FIFO were opened
    assert code == 2 and reward is None


def load_verify():
    import importlib.util

    spec = importlib.util.spec_from_file_location("verify_mod", VERIFY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_eof_trim_matches_upstream_regex():
    import random
    import re

    upstream = re.compile(r"(?:\r\n|\n)+\Z")  # /(?:\r\n|\n)+$/u in oracle-failure-evidence.mjs
    verify = load_verify()
    rng = random.Random(7)
    for _ in range(5000):
        text = "".join(rng.choice(["a", "\r", "\n", "\r\n", "é"]) for _ in range(rng.randint(0, 12)))
        assert verify._trim_eof(text.encode()) == upstream.sub("", text), repr(text)


def test_eof_trim_is_linear_on_long_newline_runs():
    import time

    verify = load_verify()
    start = time.monotonic()
    assert verify._trim_eof(b"x" + b"\n" * 200_000) == "x"
    assert time.monotonic() - start < 1.0
