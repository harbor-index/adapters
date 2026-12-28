import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


GRADER = Path(__file__).resolve().parents[1] / "src/dcp_bench_open/task-template/tests/grade.py"


class TestRewards(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.logs = Path(temp.name)
        self.case = self.logs / "input.json"
        self.case.write_text(json.dumps({
            "problem": "sudoku", "solver_image_id": "test-image", "control": "correct",
            "instance_ids": ["example"], "solution_limit": 1, "execution_timeout": 60,
            "reference_timeout": 60, "memory_mb": 2048, "cpus": 1,
        }))
        self.model = self.logs / "model.py"
        spec = importlib.util.spec_from_file_location("dcp_task_grader", GRADER)
        self.grader = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"evaluation": Mock()}):
            spec.loader.exec_module(self.grader)
        self.inspect = self.enterContext(patch.object(self.grader.subprocess, "check_output", return_value="test-image"))

    def run_grader(self):
        return self.grader.main(self.case, self.model, self.logs)

    def test_failed_inner_image_check_keeps_native_result_and_no_reward(self):
        self.model.touch()
        result = {"accepted": False, "reason": "infrastructure_error", "instances_checked": 0}
        self.grader.evaluate.return_value = result
        with self.assertRaisesRegex(RuntimeError, "infrastructure_error"):
            self.run_grader()
        self.assertEqual(json.loads((self.logs / "native-result.json").read_text()), result)
        self.assertFalse((self.logs / "reward.txt").exists())

    def test_unscorable_native_results_cannot_become_model_failures(self):
        for reason in ("reference_error", "infrastructure_error", "unsupported_capability",
                       "invalid_request", "no_instance_verified", "not_evaluated"):
            with self.subTest(reason=reason), self.assertRaisesRegex(RuntimeError, reason):
                self.grader.native_reward({"accepted": False, "reason": reason})

    def test_failed_outer_image_check_has_no_reward_even_for_missing_model(self):
        self.inspect.return_value = "wrong-image"
        with self.assertRaisesRegex(RuntimeError, "identity mismatch"):
            self.run_grader()
        self.grader.evaluate.assert_not_called()
        self.assertFalse((self.logs / "reward.txt").exists())

    def test_missing_model_after_setup(self):
        self.assertEqual(self.run_grader(), 1)
        result = json.loads((self.logs / "submission-result.json").read_text())
        self.assertEqual(result["reason"], "missing_model")
        self.grader.evaluate.assert_not_called()
        self.assertEqual((self.logs / "reward.txt").read_text(), "0\n")

    def test_native_acceptance_and_rejection(self):
        self.model.touch()
        for accepted, reason, reward in [(True, "accepted", 1), (False, "invalid_solution", 0),
                                         (False, "execution_timeout", 0), (False, "reference_timeout", 0)]:
            with self.subTest(reason=reason):
                self.grader.evaluate.return_value = {"accepted": accepted, "reason": reason}
                self.assertEqual(self.run_grader(), 1 - reward)
                self.assertEqual((self.logs / "reward.txt").read_text(), f"{reward}\n")
