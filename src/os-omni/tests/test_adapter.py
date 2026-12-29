"""Contract checks without Docker or model calls."""

import asyncio
import hashlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from os_omni import adapter, main


def load_common():
    source = adapter.TEMPLATE / "environment/common.py"
    spec = importlib.util.spec_from_file_location("adapter_common", source)
    module = importlib.util.module_from_spec(spec)
    runtime = "platforms.linux.runtime_env.controller"
    with patch.dict(
        sys.modules, {runtime: SimpleNamespace(LinuxRuntimeController=object)}
    ):
        spec.loader.exec_module(module)
    return module


class AdapterContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "upstream"
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / "LICENSE").write_text("Pinned upstream license\n")
        (self.repo / "evaluators").mkdir()
        (self.repo / "evaluators/__init__.py").write_text("")
        (self.repo / "evaluators/fake.py").write_text("# evaluator-private-sentinel\n")
        tasks = self.repo / "tasks/v1/linux"
        tasks.mkdir(parents=True)
        self.ids = ["linux.app.a", "linux.app.b"]
        entries = []
        self.instruction = "Use the GUI.\nPreserve this exact instruction."
        for ident in self.ids:
            path = tasks / f"{ident}.yaml"
            raw = {
                "task_id": ident,
                "platform": "linux",
                "instruction": self.instruction,
                "init": {"initializer_id": "initializers.fake:Setup", "params": {}},
                "evaluation": {
                    "evaluator_id": "evaluators.fake:Evaluate",
                    "params": {"secret": "answer-private-sentinel"},
                },
                "limits": {"max_steps": 20, "step_timeout_seconds": 30},
                "metadata": {
                    "difficulty": "hard",
                    "oracle_task": "private-oracle-reference",
                },
            }
            if ident == self.ids[0]:
                raw["init"] = {
                    "initializer_id": adapter.OFFICE_INITIALIZER,
                    "params": {
                        "seed_downloads": [
                            {
                                "url": "https://example.test/input.xlsx",
                                "path": "/tmp/input.xlsx",
                            },
                            {
                                "url": "https://example.test/gold.xlsx",
                                "path": "/tmp/gold.xlsx",
                            },
                        ],
                        "open_documents_after_download": ["/tmp/input.xlsx"],
                    },
                }
                raw["evaluation"]["params"].update(
                    actual_path="/tmp/input.xlsx", expected_path="/tmp/gold.xlsx"
                )
            path.write_text(json.dumps(raw))  # JSON is also valid YAML.
            entries.append(
                {
                    "task_id": ident,
                    "track": "linux",
                    "task_path": str(path.relative_to(self.repo)),
                }
            )
        for index in range(5):
            entry = entries[1]
            raw = json.loads((self.repo / entry["task_path"]).read_text())
            raw["task_id"] = f"linux.app.extra{index}"
            path = tasks / f"{raw['task_id']}.yaml"
            path.write_text(json.dumps(raw))
            entries.append(
                {
                    "task_id": raw["task_id"],
                    "track": "linux",
                    "task_path": str(path.relative_to(self.repo)),
                }
            )
        (self.repo / "tasks/v1/manifest.json").write_text(
            json.dumps({"release": "v1", "task_count": len(entries), "tasks": entries})
        )
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.test",
            "commit",
            "-qm",
            "Fixture",
        )
        revision = self.git("rev-parse", "HEAD").strip()
        pin = patch.object(adapter, "UPSTREAM_REVISION", revision)
        pin.start()
        self.addCleanup(pin.stop)
        self.enterContext(
            patch.dict(
                adapter.COMPARISON_SHA256,
                {self.ids[0]: hashlib.sha256(b"gold fixture").hexdigest()},
            )
        )
        download = patch.object(
            adapter,
            "urlopen",
            side_effect=lambda *args, **kwargs: io.BytesIO(b"gold fixture"),
        )
        self.download = download.start()
        self.addCleanup(download.stop)

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    def build(self, **kwargs):
        return adapter.OSOmniAdapter(
            self.root / "out", source_dir=self.repo, **kwargs
        ).run()

    def test_preserves_instruction_and_hides_evaluation(self):
        self.build()
        dest = self.root / "out/linux-app-a"
        self.assertEqual((dest / "instruction.md").read_text(), self.instruction)
        public = (dest / "environment/task.json").read_text()
        self.assertNotIn("answer-private-sentinel", public)
        self.assertNotIn("private-oracle-reference", public)
        private = (dest / "tests/task.yaml").read_text()
        self.assertIn("answer-private-sentinel", private)
        config = tomllib.loads((dest / "task.toml").read_text())
        self.assertEqual(config["task"]["name"], "os-copilot/os-omni--linux-app-a")
        self.assertEqual(config["agent"]["timeout_sec"], 600)
        self.assertEqual(config["agent"]["user"], "osomni-agent")
        self.assertEqual(config["verifier"]["user"], "root")
        self.assertEqual(config["environment"]["network_mode"], "public")
        self.assertEqual(config["agent"]["network_mode"], "no-network")
        self.assertEqual(config["verifier"]["network_mode"], "no-network")
        self.assertEqual(config["metadata"]["upstream_max_steps"], 20)
        self.assertFalse((dest / "solution/reference.py").exists())

    def test_comparison_fixture_is_only_available_to_verifier(self):
        self.build(task_ids=["linux.app.a"])
        dest = self.root / "out/linux-app-a"
        public = json.loads((dest / "environment/task.json").read_text())
        raw = json.loads((dest / "tests/task.yaml").read_text())
        original = raw["init"]["params"]["seed_downloads"]
        self.assertEqual(public["init"]["params"]["seed_downloads"], original[:1])
        self.download.assert_called_once_with(original[1]["url"], timeout=60)
        self.assertEqual((dest / "tests/expected.xlsx").read_bytes(), b"gold fixture")
        self.assertNotIn(
            original[1]["url"], (dest / "environment/task.json").read_text()
        )
        self.assertEqual(
            public["init"]["params"]["open_documents_after_download"],
            ["/tmp/input.xlsx"],
        )
        common = load_common()
        task = common.task_object(raw, dest / "tests/task.yaml")
        common.use_local_comparison_fixture(task, dest / "tests")
        self.assertEqual(task.evaluation.params["actual_path"], "/tmp/input.xlsx")
        expected = task.evaluation.params["expected_path"]
        self.assertFalse(expected.startswith(("/tmp/", "/home/user/", "/home/oai/")))
        self.assertTrue(Path(expected).samefile(dest / "tests/expected.xlsx"))
        self.assertEqual(raw["evaluation"]["params"]["expected_path"], "/tmp/gold.xlsx")

    def test_redistributed_inputs_include_the_pinned_license_and_sources(self):
        (self.repo / "LICENSE").write_text("uncommitted change")
        self.build(task_ids=self.ids[:2])
        for slug in ("linux-app-a", "linux-app-b"):
            dest = self.root / "out" / slug
            info = json.loads((dest / "tests/provenance.json").read_text())
            self.assertEqual(info["license"], "Apache-2.0")
            self.assertEqual(
                (dest / info["license_file"]).read_text(), "Pinned upstream license\n"
            )
            self.assertEqual(
                info["redistributed"],
                {
                    "tests/task.yaml": info["task_path"],
                    "tests/upstream-evaluators.tar.gz": "evaluators/",
                },
            )
            if slug == "linux-app-a":
                fixture = info["comparison_fixture"]
                self.assertEqual(fixture["url"], "https://example.test/gold.xlsx")
                self.assertEqual(
                    fixture["sha256"],
                    hashlib.sha256((dest / fixture["file"]).read_bytes()).hexdigest(),
                )
            else:
                self.assertNotIn("comparison_fixture", info)

    @unittest.skipUnless(importlib.util.find_spec("harbor"), "requires Harbor 0.31.0")
    def test_harbor_scores_ordinary_fail_despite_nonzero_exit(self):
        from harbor.models.task.config import TaskOS
        from harbor.models.task.task import Task
        from harbor.models.trial.paths import TrialPaths
        from harbor.models.trial.result import TrialResult
        from harbor.verifier.verifier import Verifier

        self.build(task_ids=self.ids[:1])
        task = Task(self.root / "out/linux-app-a")
        paths = TrialPaths(self.root / "trial")
        paths.mkdir()
        # Stub the container boundary, not Harbor's parser or validity check.
        spec = importlib.util.spec_from_file_location(
            "reward", task.paths.tests_dir / "reward.py"
        )
        reward = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reward)

        async def execute(command, **kwargs):
            if command.startswith(("rm ", "chmod ")):
                return SimpleNamespace(return_code=0)
            self.assertIn("test.sh", command)
            paths.reward_json_path.write_text('{"reward": 1}')
            paths.reward_text_path.write_text("1\n")
            rc = reward.record_result(
                {"status": "FAIL", "metadata": {"returncode": 1}}, paths.verifier_dir
            )
            self.assertEqual(rc, 1)
            return SimpleNamespace(return_code=rc)

        env = SimpleNamespace(
            os=TaskOS.LINUX, exec=execute, is_path_mounted=lambda *_: True
        )
        result = asyncio.run(
            Verifier(task, paths, env, skip_tests_upload=True).verify()
        )
        self.assertEqual(result.rewards, {"reward": 0.0})
        self.assertTrue(
            TrialResult.model_construct(verifier_result=result).reward_valid
        )

    def test_missing_comparison_file_cannot_fall_back_to_guest(self):
        task = SimpleNamespace(
            evaluation=SimpleNamespace(params={"expected_path": "/tmp/gold.pptx"})
        )
        with self.assertRaisesRegex(FileNotFoundError, "expected.pptx"):
            load_common().use_local_comparison_fixture(task, self.root)

    def test_changed_reference_cannot_replace_an_existing_task(self):
        self.build(task_ids=self.ids[:1])
        self.download.side_effect = lambda *args, **kwargs: io.BytesIO(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.build(task_ids=self.ids[:1], overwrite=True)
        self.assertEqual(
            (self.root / "out/linux-app-a/tests/expected.xlsx").read_bytes(),
            b"gold fixture",
        )

    def test_generation_is_pinned_even_with_worktree_edits(self):
        (self.repo / "tasks/v1/linux/linux.app.a.yaml").write_text(
            "not the original task"
        )
        self.build(task_ids=["linux.app.a"])
        self.assertEqual(
            (self.root / "out/linux-app-a/instruction.md").read_text(), self.instruction
        )

    def test_no_overwrite_by_default(self):
        self.build()
        sentinel = self.root / "out/linux-app-a/keep.txt"
        sentinel.write_text("local change")
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertEqual(sentinel.read_text(), "local change")

    def test_overwrite_refuses_to_mix_splits(self):
        self.build()
        report = self.root / "out/generation_report.json"
        original = report.read_bytes()
        for options in ({"split": "parity"}, {"limit": 1}, {"task_ids": self.ids}):
            with (
                self.subTest(options=options),
                self.assertRaisesRegex(
                    FileExistsError, "outside the requested selection"
                ),
            ):
                self.build(overwrite=True, **options)
        self.assertEqual(report.read_bytes(), original)
        self.assertEqual(len(list((self.root / "out").glob("*/task.toml"))), 7)

    def test_unknown_id_and_missing_oracles_do_not_write(self):
        with self.assertRaises(ValueError):
            self.build(task_ids=["typo"])
        with self.assertRaises(ValueError):
            self.build(require_oracles=True)
        self.assertFalse((self.root / "out").exists())

    def test_extra_oracle_is_private_and_unverified(self):
        oracles = self.root / "references"
        oracles.mkdir()
        (oracles / "linux-app-a.py").write_text("# private-reference-sentinel\n")
        report = self.build(
            task_ids=["linux.app.a"], oracle_dir=oracles, require_oracles=True
        )
        dest = self.root / "out/linux-app-a"
        self.assertEqual(report["oracle_available"], 1)
        self.assertNotIn("oracle_verified", report["tasks"][0])
        self.assertIn(
            "private-reference-sentinel", (dest / "solution/reference.py").read_text()
        )
        self.assertNotIn(
            "private-reference-sentinel", (dest / "environment/task.json").read_text()
        )

    def test_cli_reports_only_generation_facts(self):
        out = self.root / "out"
        args = [
            "os-omni",
            "--source-dir",
            str(self.repo),
            "--output-dir",
            str(out),
            "--split",
            "parity",
        ]
        with (
            patch.object(sys, "argv", args),
            patch("sys.stdout", new_callable=io.StringIO) as stdout,
        ):
            main.main()
        self.assertEqual(
            stdout.getvalue().strip(), "Generated 5 tasks; 0 have reference scripts."
        )
        report = json.loads((out / "generation_report.json").read_text())
        self.assertEqual(report["generated_tasks"], 5)
        self.assertNotIn("runtime_verified", report)
        self.assertNotIn("parity_status", report)

    def test_invalid_limit(self):
        with self.assertRaises(ValueError):
            self.build(limit=0)

    def test_probe_rejects_changed_task_before_contacting_runtime(self):
        from os_omni import probe

        self.build(task_ids=["linux.app.a"])
        task_dir = self.root / "out/linux-app-a"
        private = task_dir / "tests/task.yaml"
        private.write_text(private.read_text() + "\n# changed verifier input\n")
        revision = self.git("rev-parse", "HEAD").strip()
        with (
            patch.object(probe, "UPSTREAM_REVISION", revision),
            self.assertRaisesRegex(ValueError, "differs from the original"),
        ):
            probe.probe_task(
                task_dir,
                self.repo,
                self.root / "evidence",
                "http://127.0.0.1:9",
                "UNUSED_TEST_TOKEN",
                30,
            )
        self.assertFalse((self.root / "evidence").exists())


class PruningTests(unittest.TestCase):
    def test_pruning_removes_answers_but_keeps_initializers_and_assets(self):
        source = adapter.TEMPLATE / "environment/prune_source.py"
        spec = importlib.util.spec_from_file_location("prune_source", source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [
                ".git/objects/secret",
                "evaluators/answer.py",
                "core/llm/providers/gui_oracle_adapter.py",
                "tasks/v1/linux/task.yaml",
                "tasks/v1/linux/oracle_expected/expected.json",
                "tasks/v1/manifest.json",
                "initializers/linux/setup.py",
                "tasks/v1/linux/files/input.txt",
            ]
            for name in paths:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture")
            module.prune(root)
            for name in paths[:-2]:
                self.assertFalse((root / name).exists(), name)
            for name in paths[-2:]:
                self.assertTrue((root / name).exists(), name)


class MusicSetupTests(unittest.TestCase):
    def test_seed_generation_uses_original_transport_for_upload(self):
        module = load_common()
        task = SimpleNamespace(
            init=SimpleNamespace(
                initializer_id="initializers.linux.spotube:SpotubeInitializer",
                params={},
            )
        )
        transport = Mock()
        setup = module.initializer_context(task, transport, Path("."))
        script = 'music_root = pathlib.Path("/home/user/Music")'
        with patch.object(module, "stage_music_fixtures") as stage:
            setup["controller"].run_bash_script(script, timeout=120)
            stage.assert_called_once_with(transport, script)
        setup["controller"].run_bash_script("test -x /usr/bin/rhythmbox", timeout=10)
        transport.run_bash_script.assert_called_once_with(
            "test -x /usr/bin/rhythmbox", timeout=10
        )


class RewardContractTests(unittest.TestCase):
    def setUp(self):
        source = adapter.TEMPLATE / "tests/reward.py"
        spec = importlib.util.spec_from_file_location("reward", source)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)

    def test_only_pass_and_fail_produce_rewards(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            for status, code, reward in [("PASS", 0, "1\n"), ("FAIL", 1, "0\n")]:
                (output / "reward.json").write_text('{"reward":1}')
                self.assertEqual(
                    self.module.record_result({"status": status}, output), code
                )
                self.assertEqual((output / "reward.txt").read_text(), reward)
                self.assertFalse((output / "reward.json").exists())

    def test_non_infrastructure_command_failure_is_scored(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            summary = {"status": "FAIL", "metadata": {"returncode": 1}}
            self.assertEqual(self.module.record_result(summary, output), 1)
            self.assertEqual((output / "reward.txt").read_text(), "0\n")

    def test_shell_clears_both_rewards_before_extracting_evaluators(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            (output / "reward.json").write_text('{"reward":1}')
            (output / "reward.txt").write_text("1\n")
            script = (adapter.TEMPLATE / "tests/test.sh").read_text()
            script = (
                script.replace("/logs/verifier", tmp)
                .replace("/tests/", f"{tmp}/")
                .replace("/opt/os-omni", tmp)
            )
            result = subprocess.run(
                ["bash", "-c", script], check=False, capture_output=True
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((output / "reward.txt").exists())
            self.assertFalse((output / "reward.json").exists())

    def test_errors_never_reuse_an_old_success_reward(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            for status in ["ERROR", "SKIP", "UNDETERMINED", "UNKNOWN"]:
                (output / "reward.txt").write_text("1\n")
                (output / "reward.json").write_text('{"reward":1}')
                with self.assertRaises(RuntimeError):
                    self.module.record_result(
                        {"status": status, "message": "infra"}, output
                    )
                self.assertFalse((output / "reward.txt").exists())
                self.assertFalse((output / "reward.json").exists())
                self.assertEqual(
                    json.loads((output / "evaluation.json").read_text())["status"],
                    status,
                )

    def test_command_infrastructure_failures_produce_no_reward(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            for returncode in (126, 127):
                (output / "reward.txt").write_text("0\n")
                (output / "reward.json").write_text('{"reward":1}')
                with self.assertRaisesRegex(RuntimeError, "EVALUATION_ERROR"):
                    self.module.record_result(
                        {"status": "FAIL", "metadata": {"returncode": returncode}},
                        output,
                    )
                self.assertFalse((output / "reward.txt").exists())
                self.assertFalse((output / "reward.json").exists())
                summary = json.loads((output / "evaluation.json").read_text())
                self.assertEqual(summary["status"], "EVALUATION_ERROR")
                self.assertEqual(summary["upstream_status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
