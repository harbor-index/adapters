import hashlib
import importlib.util
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

TEMPLATE = Path(__file__).parents[1] / "src/axionlimitbench/task-template/tests"
spec = importlib.util.spec_from_file_location("score", TEMPLATE / "score.py")
score = importlib.util.module_from_spec(spec)
spec.loader.exec_module(score)


class VerifierTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "result.json"
        self.reward = self.root / "reward.txt"
        self.curve = self.root / "data/ground_truth/reference.txt"
        self.curve.parent.mkdir(parents=True)
        self.curve.write_text("1 2\n2 3\n")
        digest = hashlib.sha256(self.curve.read_bytes()).hexdigest()
        task = {"arxiv_id": "0807.2926", "curve_sha256": {self.curve.name: digest}}
        (self.root / "task.json").write_text(json.dumps(task))
        self.enterContext(patch.object(score, "TESTS_DIR", self.root))
        self.enterContext(patch.object(score.sys, "argv", ["score.py", str(self.output), str(self.root)]))
        self.enterContext(redirect_stdout(StringIO()))

    def test_missing_or_invalid_prediction_gets_zero(self):
        with patch.object(score, "grade") as grade:
            for data in (None, b"\xff", b"{", b"[]", b'{"data_points":42}', b'{"coupling_type":[]}'):
                with self.subTest(data=data):
                    if data is not None:
                        self.output.write_bytes(data)
                    self.assertEqual(score.main(), 0)
                    self.assertEqual(self.reward.read_text(), "0\n")
                    self.reward.unlink()
            grade.assert_not_called()

    def test_normalisation_overflow_gets_zero(self):
        self.output.write_text(json.dumps({"data_points": [[1, 10**400]]}))
        self.assertEqual(score.main(), 0)
        self.assertEqual(self.reward.read_text(), "0\n")

    def test_scoring_error_does_not_write_reward(self):
        self.output.write_text('{"data_points": [[1, 2]]}')
        with patch.object(score, "grade", side_effect=ValueError("broken reference")):
            with self.assertRaisesRegex(ValueError, "broken reference"):
                score.main()
        self.assertFalse(self.reward.exists())

    def test_missing_task_metadata_does_not_write_reward(self):
        (self.root / "task.json").unlink()
        with self.assertRaises(FileNotFoundError):
            score.main()
        self.assertFalse(self.reward.exists())

    def test_damaged_curve_never_scores_as_a_failed_prediction(self):
        self.output.write_text('{"data_points": [[1, 2]]}')
        self.curve.write_text("1 2\n")
        with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
            score.main()
        self.assertFalse(self.reward.exists())
        self.curve.unlink()
        with self.assertRaises(FileNotFoundError):
            score.main()
        self.assertFalse(self.reward.exists())

    def test_symlink_is_reported_without_reading_target(self):
        self.output.symlink_to(self.root / "task.json")
        with patch.object(score, "grade") as grade:
            score.main()
            grade.assert_not_called()
        self.assertEqual(self.reward.read_text(), "0\n")
        report = json.loads((self.root / "score.json").read_text())
        self.assertEqual(report["error"], "symlinked result rejected")
