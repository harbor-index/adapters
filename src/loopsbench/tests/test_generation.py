from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
import fcntl
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import Event
import tomllib
import unittest
from unittest.mock import patch

import yaml

from loopsbench.adapter import LoopsBenchAdapter
from loopsbench.main import PARITY_TASK_IDS
from loopsbench.parity import check_version, prepare, SMOKE_IDS
from loopsbench.verifier_network import prepare_upstream


class GenerationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.output = self.root / "output"

    def make_task(self, task_id="distributed-fs-chfs"):
        task = self.source / ("task_" + task_id.replace("-", "_"))
        task.mkdir()
        (task / "task.yaml").write_text("instruction: Original\n", encoding="utf-8")
        (task / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
        for name in ("run-tests.sh", "solution.sh"):
            (task / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        if task_id == "distributed-fs-chfs":
            root = task / "base/test"
            (root / "distributed").mkdir(parents=True)
            (root / "CMakeLists.txt").write_text("TEST_FILTER RaftTest*")
            (root / "distributed/distributed_client_test.cc").write_text("bool start = false;\n" * 2)
            (root / "distributed/metadata_server_test.cc").write_text("bool is_started = false;\n" * 4)
            (task / "tests").mkdir()
            (task / "tests/test_outputs.py").write_text('"--output-on-failure",\n            "-j8",')
        return task

    def test_chfs_repair_is_local_and_replaces_old_empty_match_runner(self):
        src = self.make_task()
        task, = self.adapter().run()
        runner = task / "tests/test_outputs.py"
        self.assertIn("--no-tests=error", runner.read_text())
        original = src / "tests/test_outputs.py"
        self.assertNotIn("--no-tests=error", original.read_text())
        runner.write_bytes(original.read_bytes())
        self.assertEqual(self.adapter().run(), [task])
        self.assertIn("--no-tests=error", runner.read_text())
        self.assertIn("TEST_FILTER", (src / "base/test/CMakeLists.txt").read_text())
        (src / "base/test/CMakeLists.txt").write_text("changed discovery")
        with self.assertRaisesRegex(ValueError, "Unexpected ChFS fixture"):
            self.adapter(overwrite=True).run()

    def test_chfs_control_changes_only_the_test_fixtures_in_both_copies(self):
        src = self.make_task()
        task, = self.adapter(bundle="c47e13a").run()
        cmake = task / "environment/base/test/CMakeLists.txt"
        self.assertIn('TEST_PREFIX "${chfs_test_name}."', cmake.read_text())
        for filename, expected in [("distributed_client_test.cc", 2), ("metadata_server_test.cc", 4)]:
            path = cmake.parent / "distributed" / filename
            self.assertEqual(path.read_text().count("std::atomic<bool>"), expected)
        runner = task / "tests/test_outputs.py"
        runner.write_text(runner.read_text() + "# unexpected edit")
        with self.assertRaisesRegex(ValueError, "ChFS test runners differ"):
            prepare_upstream(src, task, self.root / "upstream")

    def adapter(self, **kwargs):
        return LoopsBenchAdapter(self.source, self.output, **kwargs)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "loopsbench.main", "--tasks-dir", str(self.source),
             "--output-dir", str(self.output), *args],
            capture_output=True, text=True, check=False,
        )

    def test_release_excludes_net_os_labs(self):
        self.make_task("net-os-labs")
        self.make_task()
        self.assertEqual(self.adapter().run(), [self.output / "distributed-fs-chfs"])

    def test_unsupported_sources_are_rejected_even_on_resume(self):
        src = self.make_task()
        def configure(sources):
            (src / "task.yaml").write_text(yaml.safe_dump(
                {"instruction": "Original", "result_sources": sources}))

        terminal = {"format": "terminal-text", "path": "post-test.txt", "fallback": True}
        configure([{"format": "junit", "required": True}])
        with self.assertRaisesRegex(ValueError, "unsupported result_sources"):
            self.adapter().run()
        configure([terminal])
        self.adapter().run()
        for sources in [[terminal, terminal], [dict(terminal, path="other.txt")], None]:
            with self.subTest(sources=sources):
                configure(sources)
                with self.assertRaisesRegex(ValueError, "unsupported result_sources"):
                    self.adapter().run()

    def test_sample_reproduces_from_archived_difficulties(self):
        groups = defaultdict(list)
        with (Path(__file__).parents[1] / "evidence/sampling-frame.csv").open() as f:
            for row in csv.DictReader(f):
                task = row["task"]
                groups[row["difficulty"], bool(re.search(r"-seg[0-9]+$", task))].append(task)
        total = sum(map(len, groups.values()))
        self.assertEqual(total, 104)
        places = {key: len(ids) * 10 // total for key, ids in groups.items()}
        order = sorted(groups, key=lambda key: len(groups[key]) * 10 % total, reverse=True)
        for key in order[:10 - sum(places.values())]:
            places[key] += 1
        def rank(name):
            return hashlib.sha256(f"c47e13a/{name}".encode()).digest()
        sample = [i for key, ids in groups.items() for i in sorted(ids, key=rank)[:places[key]]]
        self.assertCountEqual(sample, PARITY_TASK_IDS)

    @patch("loopsbench.parity.native_prompts", return_value=["test\n  prompt"])
    def test_gemini_plan_preserves_lines_and_uses_host_agents(self, render):
        task = "numpy-dl-aics-style"
        self.make_task(task)
        self.adapter(bundle="c47e13a").run()
        plan = self.root / "pilot"
        prepare(self.source, self.output, plan, split="pilot", model="gemini-3.8-flash",
                base_url="https://generativelanguage.googleapis.com/v1beta", version=None,
                binary=None, checkout=self.root)
        job = yaml.safe_load((plan / "harbor.yaml").read_text())
        native = yaml.safe_load((plan / task / "run.yaml").read_text())
        self.assertTrue(render.call_args.kwargs["gemini"])
        self.assertNotIn("agent", native)
        self.assertEqual(native["network"]["agent"], {"network_mode": "no-network"})
        self.assertEqual(native["agent_import_path"], "native_agent:GeminiTerminal")
        self.assertEqual(job["agents"][0]["import_path"], "harbor_agent:GeminiTerminal")
        frozen = Path(job["tasks"][0]["path"])
        self.assertEqual((frozen / "instruction.md").read_bytes(), b"test\n  prompt")
        config = tomllib.loads((frozen / "task.toml").read_text())
        self.assertIn("round 0:", config["environment"]["healthcheck"]["command"])
        self.assertNotIn("healthcheck", (self.output / task / "task.toml").read_text())

    @patch("loopsbench.parity.native_prompts", return_value=["normalized prompt"])
    def test_mini_swe_agent_gemini_plan_matches_both_harnesses(self, render):
        task = "numpy-dl-aics-style"
        self.make_task(task)
        self.adapter(bundle="c47e13a").run()
        plan = self.root / "mini-pilot"
        prepare(self.source, self.output, plan, split="pilot", model="gemini/gemini-3.8-flash",
                base_url="https://generativelanguage.googleapis.com/v1beta", version="2.2.8",
                binary=None, checkout=self.root)
        job = yaml.safe_load((plan / "harbor.yaml").read_text())
        native = yaml.safe_load((plan / task / "run.yaml").read_text())
        self.assertTrue(render.call_args.kwargs["mini_swe_agent"])
        self.assertEqual(native["agent"], "mini-swe-agent")
        self.assertEqual(native["model"], "gemini/gemini-3.8-flash")
        self.assertEqual(native["network"]["agent"], {
            "network_mode": "allowlist", "allowed_hosts": ["generativelanguage.googleapis.com"]
        })
        agent_cfg = job["agents"][0]
        self.assertEqual(agent_cfg["name"], "mini-swe-agent")
        self.assertEqual(agent_cfg["model_name"], "gemini/gemini-3.8-flash")
        self.assertNotIn("model_api_key_name", agent_cfg)
        self.assertEqual(agent_cfg["extra_allowed_hosts"], ["generativelanguage.googleapis.com"])
        self.assertEqual(agent_cfg["kwargs"]["version"], "2.2.8")
        self.assertEqual(agent_cfg["kwargs"]["cost_limit"], "0")
        self.assertEqual(agent_cfg["kwargs"]["config"], {"agent": {"agent_class": "default"}})
        frozen = Path(job["tasks"][0]["path"])
        self.assertEqual((frozen / "instruction.md").read_bytes(), b"normalized prompt")

    def test_failed_new_generation_leaves_no_task_and_can_be_retried(self):
        self.make_task()
        adapter = self.adapter()
        generate = adapter.generate_task

        def fail_after_generation(src, staged):
            generate(src, staged)
            self.assertTrue((staged / "task.toml").is_file())
            self.assertEqual(list(self.output.glob("*/task.toml")), [])
            raise OSError("generation interrupted")

        with patch.object(adapter, "generate_task", side_effect=fail_after_generation):
            with self.assertRaisesRegex(OSError, "generation interrupted"):
                adapter.run()
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertEqual(adapter.run(), [self.output / "distributed-fs-chfs"])

    def test_legacy_complete_task_is_kept_and_failed_overwrite_preserves_it(self):
        source = self.make_task()
        (task,) = self.adapter().run()
        config = task / "task.toml"
        legacy_config = config.read_text(encoding="utf-8").replace(
            'environment_mode = "separate"', 'environment_mode = "shared"',
        )
        config.write_text(legacy_config, encoding="utf-8")
        verifier = task / "tests/test.sh"
        verifier.write_text(
            "".join(line for line in verifier.read_text().splitlines(keepends=True)
                    if "workspace_snapshot.py" not in line),
            encoding="utf-8",
        )
        (task / "tests/_loopsbench/workspace_snapshot.py").unlink()
        marker = task / "keep-on-failure"
        marker.touch()
        (source / "task.yaml").write_text("instruction: Updated\n", encoding="utf-8")

        self.assertEqual(self.adapter().run(), [])
        self.assertTrue(marker.is_file())
        overwrite = self.adapter(overwrite=True)

        def fail_to_publish(staged, destination):
            self.assertEqual(destination, task)
            self.assertTrue(marker.is_file())
            self.assertEqual((staged / "instruction.md").read_text(), "Updated\n")
            raise OSError("publish failed")

        with patch("loopsbench.adapter._exchange_task_dirs", side_effect=fail_to_publish):
            with self.assertRaisesRegex(OSError, "publish failed"):
                overwrite.run()
        self.assertEqual(list(self.output.iterdir()), [task])
        self.assertTrue(marker.is_file())
        self.assertEqual(config.read_text(encoding="utf-8"), legacy_config)
        self.assertEqual((task / "instruction.md").read_text(), "Original\n")

        self.assertEqual(overwrite.run(), [task])
        self.assertEqual(list(self.output.iterdir()), [task])
        self.assertFalse(marker.exists())
        self.assertEqual((task / "instruction.md").read_text(), "Updated\n")

    def test_incomplete_existing_tasks_are_retried_without_overwrite(self):
        self.make_task()
        task = self.output / "distributed-fs-chfs"
        task.mkdir(parents=True)
        (task / "instruction.md").touch()
        self.assertEqual(self.adapter().run(), [task])

        (task / "task.toml").write_text("[task\n", encoding="utf-8")
        self.assertEqual(self.adapter().run(), [task])

        (task / "tests/_loopsbench/workspace_snapshot.py").unlink()
        self.assertEqual(self.adapter().run(), [task])
        self.assertEqual(self.adapter().run(), [])

    def test_generated_task_must_be_complete_before_publishing(self):
        self.make_task()
        adapter = self.adapter()
        with patch.object(adapter, "_write_task_toml"):
            with self.assertRaisesRegex(ValueError, "produced an incomplete task"):
                adapter.run()
        self.assertEqual(list(self.output.iterdir()), [])

    def test_colliding_selected_ids_fail_before_writing(self):
        self.make_task("architecture-riscv-labs")
        self.make_task()
        duplicate = self.source / "distributed-fs-chfs"
        duplicate.mkdir()
        (duplicate / "task.yaml").touch()
        result = self.cli("--task-ids", "architecture-riscv-labs", "distributed-fs-chfs")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("both map to Harbor id 'distributed-fs-chfs'", result.stderr)
        self.assertEqual(list(self.output.iterdir()), [])

    def test_repair_rejects_output_that_would_replace_its_input(self):
        source = self.make_task().rename(self.source / "distributed-fs-chfs")
        with self.assertRaisesRegex(ValueError, "overlaps its source directory"):
            LoopsBenchAdapter(self.source, self.source).run()
        self.assertEqual((source / "task.yaml").read_text(), "instruction: Original\n")

    def test_concurrent_generators_skip_the_task_published_by_the_first(self):
        self.make_task()
        first, second = self.adapter(), self.adapter()
        generate = first.generate_task
        staged = Event()
        publish = Event()
        second_started = Event()

        def wait_to_publish(src, dst):
            generate(src, dst)
            staged.set()
            if not publish.wait(5):
                raise TimeoutError("publication did not resume")

        def run_second():
            second_started.set()
            return second.run()

        with (patch.object(first, "generate_task", side_effect=wait_to_publish),
              patch.object(second, "generate_task", wraps=second.generate_task) as second_generate,
              ThreadPoolExecutor(max_workers=2) as executor):
            initial = executor.submit(first.run)
            try:
                self.assertTrue(staged.wait(5))
                output_fd = os.open(self.output, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(output_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(output_fd)
                concurrent = executor.submit(run_second)
                self.assertTrue(second_started.wait(5))
                self.assertEqual(list(self.output.glob("*/task.toml")), [])
            finally:
                publish.set()
            self.assertEqual(initial.result(timeout=5), [self.output / "distributed-fs-chfs"])
            self.assertEqual(concurrent.result(timeout=5), [])
            second_generate.assert_not_called()

    @patch("loopsbench.parity.native_prompts", side_effect=lambda checkout, dirs, **kwargs: ["final prompt"] * len(dirs))
    def test_paired_plans_keep_exact_task_sets_and_endpoint_access(self, render):
        for task_id in PARITY_TASK_IDS:
            src = self.make_task(task_id)
            if task_id == "numpy-dl-aics-style":
                (src / "docker-compose.yaml").write_text(yaml.safe_dump({"services": {
                    "client": {"network_mode": "host"}, "tester": {"image": "task-client"}
                }}))
        self.adapter(bundle="c47e13a").run()
        for split, expected in [("smoke", SMOKE_IDS), ("full", PARITY_TASK_IDS)]:
            plan = self.root / split
            prepare(self.source, self.output, plan, split=split, model="openai/test",
                    base_url="https://model.example/v1", version="1.2.3",
                    binary=Path("/opt/test/codex"), checkout=self.root)
            job = yaml.safe_load((plan / "harbor.yaml").read_text())
            self.assertEqual([Path(t["path"]).name for t in job["tasks"]], list(expected))
            self.assertEqual(job["agents"][0]["kwargs"]["version"], "1.2.3")
            self.assertEqual(job["agents"][0]["extra_allowed_hosts"], ["model.example"])
            for task_id in expected:
                self.assertEqual((plan / "harbor-tasks" / task_id / "instruction.md").read_bytes(), b"final prompt")
                native = yaml.safe_load((plan / task_id / "run.yaml").read_text())
                self.assertEqual(native["agent"], "codex")
                self.assertEqual(native["model"], job["agents"][0]["model_name"])
                self.assertEqual(native["n_attempts"], 1)
                self.assertEqual(native["agent_kwargs"]["outer_loop_count"], 1)
                self.assertEqual(native["network"]["agent"], {
                    "network_mode": "allowlist", "allowed_hosts": ["model.example"]
                })
                source_id = "task_" + task_id.replace("-", "_")
                self.assertEqual(native["task_ids"], [source_id])
                compose = Path(native["dataset_path"]) / source_id / "docker-compose.yaml"
                self.assertNotIn("network_mode", yaml.safe_load(compose.read_text())["services"]["client"])

    def test_version_check_reads_both_pins_from_plan(self):
        executable = self.root / "codex"
        executable.write_bytes(b"\x7fELF")
        plan = self.root
        (plan / "one").mkdir()
        (plan / "one/run.yaml").write_text(yaml.safe_dump({
            "agent_kwargs": {"codex_binary": str(executable)}}))
        (plan / "harbor.yaml").write_text(yaml.safe_dump({
            "tasks": [{"path": "harbor-tasks/one"}], "agents": [{"kwargs": {"version": "1.2.3"}}]}))
        with patch("loopsbench.parity.subprocess.check_output", return_value="codex-cli 1.2.4") as run:
            with self.assertRaisesRegex(ValueError, "requires 1.2.3"):
                check_version(plan)
            run.assert_called_once_with([executable, "--version"], text=True)
            run.return_value = "codex-cli 1.2.3"
            check_version(plan)

    def test_parity_cli_checks_all_ten_tasks_including_skips(self):
        for task_id in PARITY_TASK_IDS:
            self.make_task(task_id)
        initial = self.cli("--split", "parity")
        self.assertEqual(initial.returncode, 0, initial.stderr)
        self.assertIn("10 complete tasks", initial.stderr)
        self.assertIn("(10 generated)", initial.stderr)
        self.assertEqual({p.name for p in self.output.iterdir()}, set(PARITY_TASK_IDS))

        unchanged = self.output / PARITY_TASK_IDS[0] / "task.toml"
        original_inode = unchanged.stat().st_ino
        incomplete = self.output / PARITY_TASK_IDS[1] / "environment/Dockerfile"
        incomplete.unlink()
        retry = self.cli("--split", "parity")
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertIn("10 complete tasks", retry.stderr)
        self.assertIn("(1 generated)", retry.stderr)
        self.assertTrue(incomplete.is_file())
        self.assertEqual(unchanged.stat().st_ino, original_inode)

        rerun = self.cli("--split", "parity")
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        self.assertIn("10 complete tasks", rerun.stderr)
        self.assertIn("(0 generated)", rerun.stderr)

    def test_parity_cli_rejects_missing_inputs_and_extra_tasks_before_writes(self):
        for task_id in PARITY_TASK_IDS[:-1]:
            self.make_task(task_id)
        missing = self.cli("--split", "parity")
        self.assertEqual(missing.returncode, 2, missing.stderr)
        self.assertIn(PARITY_TASK_IDS[-1], missing.stderr)
        self.assertEqual(list(self.output.iterdir()), [])

        self.make_task(PARITY_TASK_IDS[-1])
        extra = self.output / "other-task"
        extra.mkdir()
        (extra / "task.toml").touch()
        mixed = self.cli("--split", "parity", "--overwrite")
        self.assertEqual(mixed.returncode, 2, mixed.stderr)
        self.assertIn("outside the parity split: ['other-task']", mixed.stderr)
        self.assertEqual(list(self.output.iterdir()), [extra])


if __name__ == "__main__":
    unittest.main()
