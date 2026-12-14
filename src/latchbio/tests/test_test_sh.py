"""Behaviour of the task's tests/test.sh: when it leaves a reward and when it must not.

test.sh uses the fixed paths of the verifier image (/tests, /workspace,
/logs/verifier, /usr/local/bin/python3). The tests run the shipped script with
only those four paths pointed into a temporary directory.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from latchbio.oracle import TEMPLATE_TESTS_DIR

from conftest import EVALS

QC = EVALS["evals/qc/QC01_cell_counts.json"]
GOOD_QC = {"n_cells": 1500, "stats": {"median_genes": 68.5}}
WRONG_QC = {"n_cells": 1, "stats": {"median_genes": 1}}

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


class Sandbox:
    def __init__(self, root: Path, interpreter: str = sys.executable, marker: bool = True):
        self.tests = root / "tests"
        self.workspace = root / "workspace"
        self.logs = root / "logs" / "verifier"
        for directory in (self.tests, self.workspace, self.logs):
            directory.mkdir(parents=True)
        for name in ("grade.py", "graders.lock.json"):
            shutil.copy2(TEMPLATE_TESTS_DIR / name, self.tests / name)
        (self.tests / "eval_config.json").write_text(json.dumps({"id": QC["id"], "grader": QC["grader"]}))
        (self.tests / "reference_answer.json").write_text(json.dumps(GOOD_QC))
        if marker:
            (self.tests / ".verifier-image").touch()

        script = (TEMPLATE_TESTS_DIR / "test.sh").read_text()
        replacements = {
            "VERIFIER_PYTHON=/usr/local/bin/python3": f"VERIFIER_PYTHON={interpreter}",
            "/logs/verifier": str(self.logs),
            "/tests/": f"{self.tests}/",
            "--workspace /workspace": f"--workspace {self.workspace}",
        }
        for old, new in replacements.items():
            assert old in script, old
            script = script.replace(old, new)
        self.script = root / "test.sh"
        self.script.write_text(script)

    def answer(self, answer: object) -> "Sandbox":
        (self.workspace / "eval_answer.json").write_text(json.dumps(answer))
        return self

    def stale_reward(self) -> "Sandbox":
        (self.logs / "reward.txt").write_text("1\n")
        (self.logs / "reward.json").write_text('{"reward": 1}\n')
        return self

    def run(self) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(self.script)], capture_output=True, text=True)

    def rewards(self) -> dict[str, str]:
        return {path.name: path.read_text().strip() for path in sorted(self.logs.glob("reward.*"))}


def fake_interpreter(path: Path, body: str) -> str:
    path.write_text(f"#!/bin/bash\n{body}\n")
    path.chmod(0o755)
    return str(path)


def test_a_judged_answer_gets_its_reward(tmp_path):
    right = Sandbox(tmp_path / "right").answer(GOOD_QC).stale_reward()
    assert right.run().returncode == 0
    assert right.rewards() == {"reward.txt": "1"}

    # A wrong answer and a missing answer are judged: reward 0, even over a stale 1.
    wrong = Sandbox(tmp_path / "wrong").answer(WRONG_QC).stale_reward()
    assert wrong.run().returncode == 0
    assert wrong.rewards() == {"reward.txt": "0"}

    missing = Sandbox(tmp_path / "missing").stale_reward()
    assert missing.run().returncode == 0
    assert missing.rewards() == {"reward.txt": "0"}


def test_missing_interpreter_leaves_no_reward(tmp_path):
    sandbox = Sandbox(tmp_path, interpreter=str(tmp_path / "no" / "python3")).answer(GOOD_QC).stale_reward()
    proc = sandbox.run()
    assert proc.returncode != 0
    assert "VERIFIER ERROR" in proc.stderr and "interpreter" in proc.stderr
    assert sandbox.rewards() == {}


def test_outside_the_verifier_image_nothing_is_graded(tmp_path):
    sandbox = Sandbox(tmp_path, marker=False).answer(GOOD_QC).stale_reward()
    proc = sandbox.run()
    assert proc.returncode != 0
    assert "not in the verifier image" in proc.stderr
    assert sandbox.rewards() == {}
    assert not (sandbox.logs / "grading.json").exists()


def test_a_failing_scorer_leaves_no_reward(tmp_path):
    # The interpreter crashes, even after it has written a reward.
    crashing = fake_interpreter(
        tmp_path / "crashing-python", f'echo 1 > "{tmp_path}/a/logs/verifier/reward.txt"; exit 70'
    )
    sandbox = Sandbox(tmp_path / "a", interpreter=crashing).answer(GOOD_QC).stale_reward()
    proc = sandbox.run()
    assert proc.returncode == 70
    assert sandbox.rewards() == {}

    # The interpreter exits normally without having judged anything.
    silent = fake_interpreter(tmp_path / "silent-python", "exit 0")
    sandbox = Sandbox(tmp_path / "b", interpreter=silent).answer(GOOD_QC).stale_reward()
    proc = sandbox.run()
    assert proc.returncode != 0
    assert "without writing a reward" in proc.stderr
    assert sandbox.rewards() == {}


def test_graders_that_are_not_the_pinned_release_leave_no_reward(tmp_path):
    sandbox = Sandbox(tmp_path).answer(GOOD_QC).stale_reward()
    lock = json.loads((sandbox.tests / "graders.lock.json").read_text())
    lock["files"]["graders/base.py"] = "f" * 64
    (sandbox.tests / "graders.lock.json").write_text(json.dumps(lock))
    proc = sandbox.run()
    assert proc.returncode != 0
    assert "not the pinned release" in proc.stderr
    assert sandbox.rewards() == {}


def test_a_broken_reference_answer_leaves_no_reward(tmp_path):
    sandbox = Sandbox(tmp_path).answer(GOOD_QC).stale_reward()
    (sandbox.tests / "reference_answer.json").unlink()
    proc = sandbox.run()
    assert proc.returncode == 2
    assert sandbox.rewards() == {}
    assert json.loads((sandbox.logs / "grading.json").read_text())["outcome"] == "verifier_error"
