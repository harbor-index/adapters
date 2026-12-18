"""Check conversion of synthetic trial receipts. No model calls."""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from bbeh.adapter import REVISION, fetch, select
from scripts.score_run import harbor_scores, original_scores


def profile(side):
    return {
        "side": side,
        "driver_revision": "abc1234",
        "model": "openai/test",
        "agent": "openhands",
        "agent_version": "0.56.0",
        "settings": {
            "endpoint": "vendor-v1",
            "temperature": 0.0,
            "top_p": 1.0,
            "max_output_tokens": 4096,
            "max_iterations": 100,
            "timeout_sec": 900,
            "native_tool_calling": True,
            "system_prompt_sha256": "a" * 64,
            "tools_sha256": "b" * 64,
            "working_dir": "/workspace",
            "reasoning_effort": None,
        },
    }


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.subset = select("parity")

    def assert_run(self, run, side, score):
        self.assertEqual(run["scores"], dict.fromkeys(self.subset, score))
        self.assertEqual(
            run["manifest"],
            {**profile(side), "dataset_revision": REVISION, "task_ids": sorted(self.subset)},
        )

    def harbor_job(self):
        for key in self.subset:
            trial = {
                "task_name": f"google-deepmind/{key}",
                "finished_at": "2026-01-01T00:00:00Z",
                "exception_info": None,
                "reward_valid": True,
                "verifier_environment_mode": "separate",
                "agent_info": {
                    "name": "openhands",
                    "version": "0.56.0",
                    "model_info": {"provider": "openai", "name": "test"},
                },
                "config": {
                    "agent": {"name": "openhands", "model_name": "openai/test", "kwargs": {}},
                    "timeout_multiplier": 1,
                },
                "verifier_result": {"rewards": {"reward": 0.0}},
            }
            path = self.root / key / "result.json"
            path.parent.mkdir()
            path.write_text(json.dumps(trial), encoding="utf-8")
        return path, trial

    def test_harbor_records(self):
        path, trial = self.harbor_job()
        self.assert_run(harbor_scores(self.root, profile("harbor")), "harbor", 0)
        info = trial["agent_info"]
        for change in (
            {"exception_info": {"message": "error"}},
            {"finished_at": None},
            {"reward_valid": False},
            {"verifier_environment_mode": "shared"},
            {"agent_info": {**info, "name": "oracle"}},
            {"agent_info": {**info, "name": "other"}},
            {"agent_info": {**info, "version": "0.55.0"}},
            {"agent_info": {**info, "model_info": {"provider": "other", "name": "test"}}},
            {"agent_info": {**info, "version": None}},
            {"agent_info": {**info, "model_info": {"provider": "openai", "name": "other"}}},
            {"task_name": "google-deepmind/bbeh-mini-0003"},
            {"verifier_result": {"rewards": {"reward": True}}},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                path.write_text(json.dumps({**trial, **change}), encoding="utf-8")
                harbor_scores(self.root, profile("harbor"))
        path.unlink()
        with self.assertRaises(ValueError):
            harbor_scores(self.root, profile("harbor"))

    def test_harbor_checks_effective_settings_for_each_trial(self):
        path, trial = self.harbor_job()
        config = trial["config"]
        agent = config["agent"]
        # OpenHands can print an install warning before the version line.
        info = {**trial["agent_info"], "version": "warning\nOpenHands version: 0.56.0\n"}
        explicit = {**agent, "override_timeout_sec": 900, "kwargs": {"temperature": 0, "max_tokens": 4096}}
        matching = {**trial, "agent_info": info, "config": {**config, "agent": explicit}}
        path.write_text(json.dumps(matching), encoding="utf-8")
        self.assert_run(harbor_scores(self.root, profile("harbor")), "harbor", 0)
        for override in (
            {"agent": {**agent, "model_name": "openai/other"}},
            {"agent": {**agent, "model_name": None}},
            {"agent": {**agent, "name": "other"}},
            {"agent": {**agent, "override_timeout_sec": 300}},
            {"agent": {**agent, "max_timeout_sec": 800}},
            {"agent_timeout_multiplier": 2},
            {"timeout_multiplier": 2},
            {"agent": {**agent, "kwargs": []}},
            {"agent": {**agent, "kwargs": {"temperature": 0.8}}},
            {"agent": {**agent, "kwargs": {"temperature": False}}},
            {"agent": {**agent, "kwargs": {"max_tokens": 2048}}},
            {"agent": {**agent, "kwargs": {"max_iterations": 10}}},
            {"agent": {**agent, "kwargs": {"disable_tool_calls": True}}},
        ):
            with self.subTest(override=override), self.assertRaises(ValueError):
                changed = {**trial, "config": {**config, **override}}
                path.write_text(json.dumps(changed), encoding="utf-8")
                harbor_scores(self.root, profile("harbor"))

    def test_harbor_consistent_job_cannot_be_relabeled(self):
        self.harbor_job()
        for override in ({"side": "original"}, {"model": "openai/other"}, {"agent_version": "0.57.0"}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                harbor_scores(self.root, {**profile("harbor"), **override})

    @unittest.skipUnless(os.getenv("BBEH_SOURCE_DIR"), "Set BBEH_SOURCE_DIR to the pinned upstream root")
    def test_original_records(self):
        source = Path(os.environ["BBEH_SOURCE_DIR"])
        examples = json.loads(fetch("bbeh/mini/data.json", source))["examples"]
        for key, (index, _) in self.subset.items():
            path = self.root / f"{key}.json"
            row = examples[index - 1]
            # The standalone runner mirrors Harbor's removal of leading blank lines (row 164).
            suffix = "\n\nWrite your final answer to `/workspace/answer.txt` as UTF-8 text.\n"
            prompt = row["input"].lstrip("\n") + suffix
            record = {
                "task_id": key,
                "completed": True,
                "answer": row["target"],
                "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                "model": "openai/test",
                "agent": "openhands",
                "version": "0.56.0",
                "timeout_sec": 900,
                "native_tool_calling": True,
            }
            path.write_text(json.dumps(record), encoding="utf-8")
        self.assert_run(original_scores(self.root, source, profile("original")), "original", 1)
        path.write_text(json.dumps({**record, "answer": None}), encoding="utf-8")
        self.assertEqual(original_scores(self.root, source, profile("original"))["scores"][key], 0)
        for change in (
            {"completed": False},
            {"answer": 1},
            {"task_id": "bbeh-mini-0003"},
            {"prompt_sha256": "f" * 64},
            {"model": "openai/other"},
            {"agent": "other"},
            {"version": "0.55.0"},
            {"timeout_sec": 600},
            {"temperature": 0.8},
            {"native_tool_calling": False},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                path.write_text(json.dumps({**record, **change}), encoding="utf-8")
                original_scores(self.root, source, profile("original"))
        path.unlink()
        with self.assertRaises(ValueError):
            original_scores(self.root, source, profile("original"))
