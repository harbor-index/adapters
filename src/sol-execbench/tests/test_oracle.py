"""Offline regression tests, using only synthetic job records."""

import json
import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch
from sol_execbench.adapter import SOL_EXECBENCH_GIT_COMMIT, DATASET_REVISION
from sol_execbench.audit_oracle import audit, inventory, matches_scope


class OracleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        checksum = patch(
            "sol_execbench.audit_oracle.task_checksum", return_value="checksum"
        )
        checksum.start()
        self.addCleanup(checksum.stop)
        self.dataset = Path(temp.name) / "tasks"
        self.job = Path(temp.name) / "job"
        task = self.dataset / "demo"
        tests = task / "tests"
        (tests / "problem").mkdir(parents=True)
        (task / "task.toml").write_text("""
artifacts = [
  { source = "/workspace/solution.py", exclude = ["*"] },
  { source = "/logs/artifacts", destination = "empty-publish", exclude = ["*"] },
]
[task]
name = "sample/demo"
[verifier]
environment_mode = "separate"
network_mode = "no-network"
[agent]
network_mode = "no-network"
[environment]
network_mode = "no-network"
gpus = 1
""")
        (tests / "task_meta.json").write_text(
            json.dumps(
                {
                    "upstream_commit": SOL_EXECBENCH_GIT_COMMIT,
                    "dataset_revision": DATASET_REVISION,
                    "definition_name": "demo",
                }
            )
        )
        (tests / "problem/workload.jsonl").write_text('{"uuid":"1"}\n{"uuid":"2"}\n')
        self.verifier = self.job / "trial" / "verifier"
        self.verifier.mkdir(parents=True)
        (self.verifier / "reward.txt").write_text("1\n")
        self.artifacts = self.verifier.parent / "artifacts"
        (task / "solution").mkdir()
        (task / "solution/reference.py").write_text("example")
        (self.artifacts / "workspace").mkdir(parents=True)
        (self.artifacts / "workspace/solution.py").write_text("example")
        (self.artifacts / "empty-publish").mkdir()
        self.manifest = self.artifacts / "manifest.json"
        self.entries = [
            dict(
                source="/workspace/solution.py",
                destination="artifacts/workspace/solution.py",
                type="file",
                status="ok",
                exclude=[],
            ),
            dict(
                source="/logs/artifacts",
                destination="artifacts/empty-publish",
                type="directory",
                status="ok",
                exclude=["*"],
            ),
        ]
        self.manifest.write_text(json.dumps(self.entries))
        self.record = {
            "task_name": "sample/demo",
            "task_checksum": "checksum",
            "config": {"environment": {"type": "docker"}},
            "agent_info": {"name": "oracle"},
            "verifier_environment_mode": "separate",
            "finished_at": "2026-12-26T00:00:00Z",
            "verifier_result": {"rewards": {"reward": 1.0}},
        }
        self.result = self.verifier.parent / "result.json"
        self.result.write_text(json.dumps(self.record))
        self.traces = self.verifier / "benchmark.jsonl"
        self.write_traces(["1", "2"])

    def write_traces(self, ids, device="NVIDIA B200"):
        self.traces.write_text(
            "".join(
                json.dumps(
                    {
                        "definition": "demo",
                        "solution": "harbor_demo",
                        "workload": {"uuid": uid},
                        "evaluation": {
                            "status": "PASSED",
                            "environment": {"hardware": device},
                        },
                    }
                )
                + "\n"
                for uid in ids
            )
        )

    def check(self, outcome):
        report = audit(self.dataset, self.job, 1)
        self.assertEqual(report["outcomes"], {outcome: 1})
        self.assertEqual(report["all_passed"], outcome == "passed")
        self.assertNotIn("demo", json.dumps(report))

    def test_pass_and_denominator(self):
        self.check("passed")
        self.assertFalse(audit(self.dataset, self.job, 235)["all_passed"])

    def test_scope_rejects_substitution(self):
        import hashlib

        rows = [["sample/demo", "demo", [["1", 1], ["2", 1]]]]
        digest = hashlib.sha256(
            json.dumps(rows, separators=(",", ":")).encode()
        ).hexdigest()
        tasks = inventory(self.dataset)
        with patch.dict("sol_execbench.audit_oracle.SCOPES", {1: (2, digest)}):
            self.assertTrue(matches_scope(tasks, 1))
            self.assertFalse(matches_scope({"other": tasks["sample/demo"]}, 1))
            ids = tasks["sample/demo"][1]
            ids["1"] += 1
            del ids["2"]
            self.assertFalse(matches_scope(tasks, 1))

    def test_missing_and_duplicate(self):
        extra = self.job / "additional"
        extra.mkdir()
        (extra / "result.json").write_text(json.dumps(self.record))
        self.check("duplicate_trial")
        (extra / "result.json").write_text("invalid")
        self.result.write_text("invalid")
        self.check("missing_trial")

    def test_interrupted_retry(self):
        retry = self.job / "retry"
        retry.mkdir()
        (retry / "config.json").write_text("{}")
        report = audit(self.dataset, self.job, 1)
        self.assertFalse(report["all_passed"])
        self.assertEqual(report["incomplete_trials"], 1)

    def test_bad_traces(self):
        self.write_traces(["1", "1"])
        self.check("workload_mismatch")
        self.write_traces(["1", "2"], "NVIDIA SAMPLE")
        self.check("gpu_unconfirmed")
        self.assertTrue(audit(self.dataset, self.job, 1, "SAMPLE")["all_passed"])
        self.traces.write_text("invalid")
        self.check("unreadable_evidence")

    def test_artifact_payload(self):
        candidate = self.artifacts / "workspace/solution.py"
        candidate.write_text("wrong")
        self.check("artifact_mismatch")
        candidate.write_text("example")
        (self.artifacts / "empty-publish/.extra").write_text("unexpected")
        self.check("artifact_mismatch")

    def test_artifact_manifest(self):
        solution, publish = self.entries
        for entries in [
            [solution],
            [solution, publish, solution],
            [solution, solution],
            [solution, publish | {"destination": "artifacts/logs/artifacts"}],
            [solution, publish | {"exclude": []}],
            [solution | {"status": "failed"}, publish],
            [solution | {"type": "directory"}, publish],
        ]:
            with self.subTest(entries=entries):
                self.manifest.write_text(json.dumps(entries))
                self.check("artifact_mismatch")
        self.manifest.unlink()
        self.check("unreadable_evidence")

    def test_implicit_publish_directory_rejected(self):
        config = self.dataset / "demo/task.toml"
        old = config.read_text()
        config.write_text(
            'artifacts = ["/workspace/solution.py"]\n' + old[old.index("[task]") :]
        )
        with self.assertRaisesRegex(ValueError, "isolation"):
            inventory(self.dataset)

    def test_startup_must_be_offline(self):
        config = self.dataset / "demo/task.toml"
        config.write_text(
            config.read_text().replace(
                '[environment]\nnetwork_mode = "no-network"', "[environment]"
            )
        )
        with self.assertRaisesRegex(ValueError, "isolation"):
            inventory(self.dataset)

    def test_private_device_label(self):
        record = self.job / "device.json"
        label = "NVIDIA sample-private"
        record.write_text(json.dumps({"gpu": label}))
        self.write_traces(["1", "2"], label)
        self.check("gpu_unconfirmed")
        report = audit(self.dataset, self.job, 1, device_record=record)
        self.assertTrue(report["all_passed"])
        self.assertNotIn(label, json.dumps(report))
        self.write_traces(["1", "2"], label + "-other")
        self.assertFalse(
            audit(self.dataset, self.job, 1, device_record=record)["all_passed"]
        )
        record.write_text('{"gpu":""}')
        with self.assertRaises(ValueError):
            audit(self.dataset, self.job, 1, device_record=record)

    def test_failures_not_dropped(self):
        for update, outcome in [
            ({"config": {"environment": {"type": "other"}}}, "wrong_environment"),
            ({"task_checksum": "old"}, "different_task_revision"),
            ({"verifier_result": None}, "missing_or_invalid_reward"),
            ({"verifier_result": {"rewards": {"reward": 0}}}, "reward_zero"),
            ({"exception_info": {"exception_type": "VerifierTimeoutError"}}, "timeout"),
            ({"exception_info": {"exception_type": "BuildError"}}, "exception"),
            ({"verifier_environment_mode": "shared"}, "wrong_agent_or_mode"),
            ({"agent_info": {"name": "external"}}, "wrong_agent_or_mode"),
        ]:
            with self.subTest(outcome=outcome):
                self.result.write_text(json.dumps(self.record | update))
                self.check(outcome)


if __name__ == "__main__":
    unittest.main()
