"""The NL2Repo grader must not turn an interrupted pytest into a perfect score.

Run with: python3 -m unittest discover -s scripts/tests
"""

import importlib.util
import unittest
from pathlib import Path

_GRADE = (
    Path(__file__).resolve().parents[2]
    / "src/nl2repo/src/nl2repo/task-template/tests/grade.py"
)


def _load_grade():
    spec = importlib.util.spec_from_file_location("nl2repo_grade", _GRADE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Nl2repoGradeTests(unittest.TestCase):
    def setUp(self):
        self.grade = _load_grade()

    def test_interrupted_pytest_keeps_the_upstream_fraction(self):
        # First test passed, second called pytest.exit. Exit code 2, "1 passed".
        reward = self.grade.reward_for_counts(1, 2, [2])
        self.assertAlmostEqual(reward, 0.5)

    def test_finished_run_can_score_one(self):
        reward = self.grade.reward_for_counts(2, 2, [0])
        self.assertAlmostEqual(reward, 1.0)

    def test_failures_use_the_upstream_denominator(self):
        reward = self.grade.reward_for_counts(1, 2, [1])
        self.assertAlmostEqual(reward, 0.5)

    def test_usage_error_cannot_score_one(self):
        # A later pytest command pointed at a missing file (exit 4).
        reward = self.grade.reward_for_counts(2, 2, [0, 4])
        self.assertLess(reward, 1.0)
        self.assertAlmostEqual(reward, 0.5)

    def test_platform_skips_stay_in_the_denominator(self):
        reward = self.grade.reward_for_counts(377, 381, [0])
        self.assertAlmostEqual(reward, 377 / 381)
        self.assertLess(reward, 1.0)

    def test_shell_operators_are_not_interpreted(self):
        argv = self.grade.command_argv("pip install -e . && pytest tests > out.txt")
        self.assertIn("&&", argv)
        self.assertIn(">", argv)

    def test_hidden_files_do_not_overwrite_the_agent(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hidden = root / "hidden"
            workspace = root / "workspace"
            (hidden / "pkg").mkdir(parents=True)
            (hidden / "pkg" / "kept.py").write_text("image\n")
            (hidden / "pkg" / "gap.py").write_text("image\n")
            (workspace / "pkg").mkdir(parents=True)
            (workspace / "pkg" / "kept.py").write_text("agent\n")
            self.grade._restore_hidden(hidden, workspace)
            self.assertEqual((workspace / "pkg" / "kept.py").read_text(), "agent\n")
            self.assertEqual((workspace / "pkg" / "gap.py").read_text(), "image\n")


if __name__ == "__main__":
    unittest.main()
