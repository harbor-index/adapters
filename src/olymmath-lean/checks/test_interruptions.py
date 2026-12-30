"""Check the actual reward-file boundary without a Lean installation."""

import importlib.util
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TESTS = Path(__file__).resolve().parents[1] / "src/olymmath_lean/task-template/tests"


class RewardTest(unittest.TestCase):
    def exercise(self, stage, outcome, score):
        spec = importlib.util.spec_from_file_location("grader", TESTS / "grade.py")
        grader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(grader)
        with tempfile.TemporaryDirectory() as tmp:
            grader.TESTS = root = Path(tmp)
            grader.INPUT = root / "Candidate.lean"
            grader.INPUT.write_bytes(b"import Mathlib\n")
            grader.REWARD = root / "reward.txt"
            grader.REWARD.write_bytes(b"1\n")
            (root / "Goal.lean").touch()
            (root / "Check.lean").touch()

            def fake(cwd, uid, *args):
                step = "check" if "--run" in args else cwd.name
                if step == stage:
                    if isinstance(outcome, Exception):
                        raise outcome
                    return outcome
                if step == "submission":
                    (cwd / "Candidate.olean").touch()
                return 0

            with (
                patch.object(grader.os, "chown", create=True),
                patch.object(grader, "run_lean", fake),
            ):
                if score is None:
                    label = "Check.lean" if stage == "check" else "Candidate.lean"
                    with self.assertRaisesRegex(RuntimeError, label):
                        grader.main()
                    self.assertFalse(grader.REWARD.exists())
                else:
                    grader.main()
                    self.assertEqual(grader.REWARD.read_text(), f"{score}\n")

    def test_interruption(self):
        for result in (-9, 137, subprocess.TimeoutExpired("lean", 180)):
            with self.subTest(result=result):
                self.exercise("check", result, None)

    def test_candidate_timeout(self):
        self.exercise("submission", subprocess.TimeoutExpired("lean", 180), 0)

    def test_compiler_exit(self):
        self.exercise("submission", 1, 0)
        for status in (-9, -11, 137):
            with self.subTest(status=status):
                self.exercise("submission", status, None)

    def test_completed_check(self):
        for status in (0, 1):
            self.exercise("check", status, 1 - status)


if __name__ == "__main__":
    unittest.main()
