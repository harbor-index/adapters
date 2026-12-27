"""Synthetic unit fixtures for parsing and statistics, never benchmark results."""

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.compare_parity import METRICS, PARITY_IDS, compare, easy_metrics


class LauncherTests(unittest.TestCase):
    def test_codex_pair_and_incomplete_subset(self):
        launcher = Path(__file__).resolve().parents[1] / "scripts/run_parity.sh"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "scripts/run_agents.sh").write_text(
                'echo "$AGENTS $PROFILE $MODEL $JOB_NAME $DATASET [$TASKS]"\n'
            )
            original, adapted = root / "original", root / "adapted"
            for sample in PARITY_IDS:
                for task in (
                    original / sample,
                    adapted / ("easy-" + sample.replace("_", "-")),
                ):
                    task.mkdir(parents=True)
                    (task / "task.toml").touch()
                    (task / "environment").mkdir()
                    dockerfile = task / "environment/Dockerfile"
                    dockerfile.write_text("RUN npm install -g @openai/codex@0.162.1\n")
            env = dict(
                os.environ,
                BFB_ROOT=tmp,
                PREFIX="test",
                ORIGINAL=str(original),
                ADAPTED=str(adapted),
                PROFILE="unrelated",
                TASKS="smoke",
            )
            command = ["bash", str(launcher), "2"]
            pair = subprocess.run(
                command, env=env, capture_output=True, text=True, check=True
            )
            self.assertEqual(
                pair.stdout.splitlines(),
                [
                    f"codex deepseek-v41-flash deepseek-v41-flash test-o2 {original} []",
                    f"codex deepseek-v41-flash deepseek-v41-flash test-h2 {adapted} []",
                ],
            )
            sanity = subprocess.run(
                [*command[:-1], "sanity"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("test-osanity", sanity.stdout)
            self.assertIn("[ict_000 ict_020 ict_040 ict_060 ict_080]", sanity.stdout)
            self.assertIn(
                "[easy-ict-000 easy-ict-020 easy-ict-040 easy-ict-060 easy-ict-080]",
                sanity.stdout,
            )
            dockerfile.write_text("FROM old-runtime\n")
            stale = subprocess.run(
                command, env=env, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(stale.returncode, 0)
            self.assertEqual(stale.stdout, "")
            dockerfile.write_text(
                "FROM localhost/blenderfacebench-runtime/agent:5.2.1-codex-0.162.1\n"
            )
            (root / "jobs/test-h2").mkdir(parents=True)
            existing = subprocess.run(
                command, env=env, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(existing.returncode, 0)
            self.assertEqual(existing.stdout, "")
            (root / "jobs/test-h2").rmdir()
            (adapted / "easy-ict-090/task.toml").unlink()
            failed = subprocess.run(
                command, env=env, capture_output=True, text=True, check=False
            )
            self.assertNotEqual(failed.returncode, 0)
            self.assertEqual(failed.stdout, "")


class ParityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.jobs = [Path(tmp.name) / str(i) for i in range(4)]
        for index, job in enumerate(self.jobs):
            job.mkdir()
            (job / "result.json").write_text(
                json.dumps(
                    {
                        "finished_at": "2000-01-01T01:02:00Z",
                        "n_total_trials": len(PARITY_IDS),
                        "stats": {
                            "n_completed_trials": len(PARITY_IDS),
                            "n_errored_trials": 0,
                        },
                    }
                )
            )
            for sample in PARITY_IDS:
                name = sample if index < 2 else "easy-" + sample.replace("_", "-")
                directory = job / sample
                directory.mkdir(parents=True)
                trial = {
                    "task_name": "blenderfacebench/" + name,
                    "agent_info": {
                        "name": "codex",
                        "version": "0.162.1",
                        "model_info": {"name": "fixture"},
                    },
                    "exception_info": None,
                    "agent_execution": {
                        "started_at": "2000-01-01T00:00:00Z",
                        "finished_at": "2000-01-01T01:00:01Z",
                    },
                    "verifier": {
                        "started_at": "2000-01-01T01:00:05Z",
                        "finished_at": "2000-01-01T01:01:00Z",
                    },
                    "finished_at": "2000-01-01T01:01:01Z",
                    "verifier_environment_mode": "separate",
                    "verifier_result": {
                        "rewards": {
                            "init_f005": 0,
                            "init_f01": 0,
                            "init_f05": 0,
                            "f01": 0,
                            "f05": 0,
                            "init_f02": 0,
                            "submitted": 1,
                            "replay_success": 1,
                            "reward": index / 4,
                            **dict.fromkeys(METRICS, index / 4),
                        }
                    },
                }
                (directory / "result.json").write_text(json.dumps(trial))
                logs = directory / "verifier"
                logs.mkdir()
                (logs / "reward.json").write_text(
                    json.dumps(trial["verifier_result"]["rewards"])
                )
                (logs / "report.json").write_text(
                    json.dumps(
                        {
                            "status": "scored",
                            "sample_id": sample,
                            "init_replay": {"success": True},
                            "replay": {"success": True},
                            "secondary": {
                                "novel_views": {
                                    "status": "computed",
                                    "views": [
                                        {"silhouette_iou": index / 4} for _ in range(10)
                                    ],
                                    "mean_silhouette_iou": index / 4,
                                }
                            },
                            "hidden_views": {
                                "success": True,
                                "renders": [f"view_{i}.png" for i in range(10)],
                            },
                        }
                    )
                )

        self.folder = self.jobs[0] / PARITY_IDS[0]
        self.result = self.folder / "result.json"
        self.report = self.folder / "verifier/report.json"

    def test_exceptions_with_intact_rewards_block_comparison(self):
        trial = json.loads(self.result.read_text())
        for kind in (
            "EnvironmentBuildError",
            "NetworkConnectionError",
            "VerifierTimeoutError",
            "AgentTimeoutError",
        ):
            with self.subTest(kind=kind):
                trial["exception_info"] = {"exception_type": kind}
                before = json.dumps(trial)
                self.result.write_text(before)
                with self.assertRaisesRegex(ValueError, "Trial exception"):
                    compare(self.jobs[:2], self.jobs[2:])
                with self.assertRaises(ValueError):
                    compare(
                        self.jobs[:2], self.jobs[2:], reviewed_deadlines=[self.folder]
                    )
                self.assertEqual(self.result.read_text(), before)

    def test_reviewed_deadline_requires_full_budget_and_successful_verification(self):
        trial = json.loads(self.result.read_text())
        trial["exception_info"] = {
            "exception_type": "AgentTimeoutError",
            "exception_message": "Agent execution timed out after 3600.0 seconds",
            "occurred_at": "2000-01-01T01:00:02Z",
        }
        self.result.write_text(json.dumps(trial))
        job = self.jobs[0] / "result.json"
        summary = json.loads(job.read_text())
        summary["stats"]["n_errored_trials"] = 1
        job.write_text(json.dumps(summary))
        with self.assertRaisesRegex(ValueError, "Trial exception"):
            compare(self.jobs[:2], self.jobs[2:])

        def reviewed():
            return compare(
                self.jobs[:2], self.jobs[2:], reviewed_deadlines=[self.folder]
            )

        output = reviewed()
        self.assertEqual(
            output["reviewed_deadlines"],
            {"original": [[PARITY_IDS[0]], []], "harbor": [[], []]},
        )
        self.assertEqual(output["f005"]["original"]["runs"], [0, 0.25])
        for phase, field, value in (
            ("agent_execution", "finished_at", "2000-01-01T00:10:00Z"),
            ("exception_info", "occurred_at", "2000-01-01T01:01:00Z"),
            ("verifier", "finished_at", None),
        ):
            with self.subTest(phase=phase):
                changed = json.loads(json.dumps(trial))
                changed[phase][field] = value
                self.result.write_text(json.dumps(changed))
                with self.assertRaisesRegex(ValueError, "execution timing"):
                    reviewed()
        self.result.write_text(json.dumps(trial))
        self.report.write_text(
            json.dumps(
                {
                    "status": "grader_error",
                    "sample_id": PARITY_IDS[0],
                    "init_replay": {"success": True},
                }
            )
        )
        with self.assertRaisesRegex(ValueError, "Invalid grader"):
            reviewed()

    def test_agent_termination_is_explicit_and_preserves_session_end_score(self):
        folder = self.jobs[3] / PARITY_IDS[0]
        result = folder / "result.json"
        trial = json.loads(result.read_text())
        trial["agent_execution"]["finished_at"] = "2000-01-01T00:30:00Z"
        trial["exception_info"] = {
            "exception_type": "NonZeroAgentExitCodeError",
            "exception_message": "Command failed (exit 137): codex exec",
            "occurred_at": "2000-01-01T00:30:01Z",
        }
        result.write_text(json.dumps(trial))
        job = folder.parent / "result.json"
        summary = json.loads(job.read_text())
        summary["stats"]["n_errored_trials"] = 1
        job.write_text(json.dumps(summary))
        artifact = folder / "artifacts/app/submission/solution.py"
        artifact.parent.mkdir(parents=True)
        artifact.write_text("# checkpoint")
        report = folder / "verifier/report.json"
        data = json.loads(report.read_text())
        data["submission_sha256"] = hashlib.sha256(artifact.read_bytes()).hexdigest()
        report.write_text(json.dumps(data))
        trajectory = folder / "agent/trajectory.json"
        trajectory.parent.mkdir()

        def record(cmd):
            call = {"function_name": "exec_command", "arguments": {"cmd": cmd}}
            trajectory.write_text(
                json.dumps({"steps": [{"source": "agent", "tool_calls": [call]}]})
            )

        def reviewed():
            return compare(self.jobs[:2], self.jobs[2:], reviewed_terminations=[folder])

        record("echo hello")
        with self.assertRaisesRegex(ValueError, "termination command"):
            reviewed()
        record("pkill -f blender")
        with self.assertRaisesRegex(ValueError, "Trial exception"):
            compare(self.jobs[:2], self.jobs[2:])
        output = reviewed()
        self.assertEqual(
            output["reviewed_agent_terminations"]["harbor"], [[], [folder.name]]
        )
        self.assertEqual(output["f005"]["harbor"]["runs"], [0.5, 0.75])
        with self.assertRaisesRegex(ValueError, "Conflicting reviews"):
            compare(
                self.jobs[:2],
                self.jobs[2:],
                reviewed_terminations=[folder],
                reviewed_deadlines=[folder],
            )
        artifact.write_text("# changed")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            reviewed()
        trial["exception_info"]["exception_type"] = "NetworkConnectionError"
        result.write_text(json.dumps(trial))
        with self.assertRaisesRegex(ValueError, "mismatched review"):
            reviewed()

    def test_non_model_or_missing_model_rejected(self):
        trial = json.loads(self.result.read_text())
        for name, model in (("nop", "fixture"), ("oracle", "fixture"), ("codex", "")):
            with self.subTest(name=name):
                trial["agent_info"].update(name=name, model_info={"name": model})
                self.result.write_text(json.dumps(trial))
                with self.assertRaisesRegex(ValueError, "Expected codex"):
                    compare(self.jobs[:2], self.jobs[2:])

    def test_incomplete_or_inconsistent_grading_rejected(self):
        trial = json.loads(self.result.read_text())
        trial["verifier"]["finished_at"] = None
        before = self.result.read_text()
        self.result.write_text(json.dumps(trial))
        with self.assertRaisesRegex(ValueError, "execution timing"):
            compare(self.jobs[:2], self.jobs[2:])
        self.result.write_text(before)
        data = json.loads(self.report.read_text())
        data["secondary"]["novel_views"]["mean_silhouette_iou"] = 1
        self.report.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "Incomplete hidden views"):
            compare(self.jobs[:2], self.jobs[2:])
        data["secondary"]["novel_views"]["mean_silhouette_iou"] = 0
        data["hidden_views"]["success"] = False
        self.report.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "Incomplete hidden views"):
            compare(self.jobs[:2], self.jobs[2:])
        (self.report.parent / "reward.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "Inconsistent verifier rewards"):
            compare(self.jobs[:2], self.jobs[2:])

    def test_incomplete_job_or_unaccounted_errors_block_comparison(self):
        job = self.jobs[0] / "result.json"
        summary = json.loads(job.read_text())
        summary["stats"]["n_completed_trials"] -= 1
        job.write_text(json.dumps(summary))
        with self.assertRaisesRegex(ValueError, "Unfinished"):
            compare(self.jobs[:2], self.jobs[2:])
        summary["stats"].update(n_completed_trials=len(PARITY_IDS), n_errored_trials=1)
        job.write_text(json.dumps(summary))
        with self.assertRaisesRegex(ValueError, "Unaccounted"):
            compare(self.jobs[:2], self.jobs[2:])

    def test_grader_confirmed_model_zeros_count(self):
        trial = json.loads(self.result.read_text())
        rewards = trial["verifier_result"]["rewards"]
        for status in ("not_submitted", "replay_failed"):
            with self.subTest(status=status):
                report = {
                    "status": status,
                    "sample_id": PARITY_IDS[0],
                    "init_replay": {"success": True},
                }
                if status == "replay_failed":
                    report["replay"] = {"success": False}
                rewards.update(
                    submitted=int(status == "replay_failed"), replay_success=0
                )
                self.result.write_text(json.dumps(trial))
                self.report.write_text(json.dumps(report))
                (self.report.parent / "reward.json").write_text(json.dumps(rewards))
                output = compare(self.jobs[:2], self.jobs[2:])
                self.assertEqual(output["f005"]["original"]["runs"], [0, 0.25])

    def test_easy_gain_and_counts(self):
        rows = [
            {"f005": 0.75, "init_f005": 0.5},
            {"f005": 0, "init_f005": 0.5},
            {"f005": 0, "init_f005": 0},
            {"f005": 1, "init_f005": 1},
        ]
        self.assertEqual(easy_metrics(rows), {"gain_f005": -1 / 6, "beats_init": 1})
        self.assertIsNone(easy_metrics(rows[-1:])["gain_f005"])
        paired = compare(self.jobs[:2], self.jobs[2:])
        self.assertEqual(paired["gain_f005"], paired["f005"])
        self.assertEqual(paired["beats_init"]["original"]["runs"], [0, 10])
        self.assertEqual(paired["beats_init"]["harbor"]["runs"], [10, 10])

    def test_pairing_and_stats(self):
        result = compare(self.jobs[:2], self.jobs[2:])["f005"]
        self.assertEqual(result["original"]["runs"], [0, 0.25])
        self.assertAlmostEqual(result["original"]["sem"], 0.125)
        self.assertEqual(result["paired_run_mse"], 0.25)
        self.assertFalse(result["ranges_overlap"])

    def test_reused_job_or_missing_trial_rejected(self):
        with self.assertRaisesRegex(ValueError, "different job"):
            compare(self.jobs[:2], self.jobs[:2])
        (self.jobs[0] / PARITY_IDS[0] / "result.json").unlink()
        with self.assertRaisesRegex(ValueError, "Expected all"):
            compare(self.jobs[:2], self.jobs[2:])
