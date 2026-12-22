import json
import runpy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

check = runpy.run_path(str(Path(__file__).resolve().parents[1] / "offline/pr_check.py"))


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.result = dict(
            task_name="robowild/01-01-dexmate",
            finished_at="2026-12-12",
            task_checksum="current",
            agent_info={"name": "oracle"},
            verifier_result={"rewards": {"reward": 1.0}},
            exception_info=None,
        )

    def test_requires_current_successful_oracle(self):
        verify = check["verified"]
        self.assertTrue(verify(self.result, "current"))
        for key, value in [
            ("task_checksum", "old"),
            ("finished_at", None),
            ("exception_info", {}),
            ("agent_info", {"name": "codex"}),
            ("verifier_result", None),
            ("verifier_result", {"rewards": {"reward": True}}),
            ("verifier_result", {"rewards": {"reward": 0}}),
        ]:
            with self.subTest(key=key, value=value):
                self.assertFalse(verify({**self.result, key: value}, "current"))

    def test_no_missing_or_duplicate_results(self):
        with TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job / "result.json").write_text(
                json.dumps(dict(finished_at="2026-12-12", n_total_trials=1))
            )
            collect = check["collect"]
            sums = {"01-01-dexmate": "current"}
            with self.assertRaises(ValueError):
                collect([job], sums)
            (job / "trial").mkdir()
            (job / "trial/result.json").write_text(json.dumps(self.result))
            self.assertEqual(collect([job], sums), set(sums))
            with self.assertRaises(ValueError):
                collect([job, job], sums)
