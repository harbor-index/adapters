import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from agentorch.summarize import METRICS, harbor_rows, summarize


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.job = Path(self.tmp.name)
        self.inventory = {"agentorch-10": {"10__v00"}, "agentorch-20": {"20__v00"}}

    def trial(self, folder, task, variants):
        target = self.job / folder
        (target / "verifier").mkdir(parents=True)
        (target / "result.json").write_text(
            json.dumps(
                {
                    "task_name": f"workato/{task}",
                    "verifier_result": {"rewards": {"reward": 1}},
                }
            )
        )
        (target / "verifier" / "variants.json").write_text(
            json.dumps(
                [
                    {
                        "task_id": variant,
                        "status": "ok",
                        **dict.fromkeys(METRICS, reward),
                    }
                    for variant, reward in variants
                ]
            )
        )

    def test_distinct_sops_summarize(self):
        self.trial("first", "agentorch-10", [("10__v00", 1)])
        self.trial("second", "agentorch-20", [("20__v00", 0)])
        self.assertEqual(
            summarize(harbor_rows(self.job, self.inventory), 2)[
                "orchestration_accuracy"
            ],
            0.5,
        )

    def test_duplicate_sop_rejected_even_when_trial_count_matches(self):
        self.trial("first", "agentorch-10", [("10__v00", 1)])
        self.trial("second", "agentorch-10", [("10__v00", 1)])
        with self.assertRaisesRegex(ValueError, "Duplicate Harbor trial"):
            harbor_rows(self.job, self.inventory)

    def test_duplicate_variant_cannot_replace_missing_variant(self):
        self.trial("first", "agentorch-10", [("10__v00", 1), ("10__v00", 1)])
        self.trial("second", "agentorch-20", [("20__v00", 0)])
        self.inventory["agentorch-10"].add("10__v01")
        with self.assertRaisesRegex(ValueError, "Variant inventory mismatch"):
            harbor_rows(self.job, self.inventory)
