"""Check conversion of synthetic trial receipts. No model calls."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from bbeh.adapter import fetch, select
from scripts.score_run import harbor_scores, original_scores


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.subset = select("parity")

    def test_harbor_records(self):
        for key in self.subset:
            trial = {
                "task_name": f"google-deepmind/{key}",
                "finished_at": "2026-01-01T00:00:00Z",
                "exception_info": None,
                "reward_valid": True,
                "verifier_environment_mode": "separate",
                "agent_info": {"name": "mock", "version": "1", "model_info": {"name": "test"}},
                "verifier_result": {"rewards": {"reward": 0.0}},
            }
            path = self.root / key / "result.json"
            path.parent.mkdir()
            path.write_text(json.dumps(trial))
        self.assertEqual(harbor_scores(self.root), dict.fromkeys(self.subset, 0))
        for change in (
            {"exception_info": {"message": "error"}},
            {"reward_valid": False},
            {"agent_info": {"name": "oracle", "version": "1"}},
            {"agent_info": {"name": "other", "version": "1", "model_info": {"name": "test"}}},
            {"task_name": "google-deepmind/bbeh-mini-0003"},
            {"verifier_result": {"rewards": {"reward": True}}},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                path.write_text(json.dumps({**trial, **change}))
                harbor_scores(self.root)
        path.unlink()
        with self.assertRaises(ValueError):
            harbor_scores(self.root)

    @unittest.skipUnless(os.getenv("BBEH_SOURCE_DIR"), "Set BBEH_SOURCE_DIR to the pinned upstream root")
    def test_original_records(self):
        source = Path(os.environ["BBEH_SOURCE_DIR"])
        examples = json.loads(fetch("bbeh/mini/data.json", source))["examples"]
        for key, (index, _) in self.subset.items():
            path = self.root / f"{key}.json"
            path.write_text(json.dumps({"completed": True, "answer": examples[index - 1]["target"]}))
        self.assertEqual(original_scores(self.root, source), dict.fromkeys(self.subset, 1))
        path.write_text(json.dumps({"completed": True, "answer": None}))
        self.assertEqual(original_scores(self.root, source)[key], 0)
        path.write_text(json.dumps({"completed": False, "answer": None}))
        with self.assertRaises(ValueError):
            original_scores(self.root, source)
