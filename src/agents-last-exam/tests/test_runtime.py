"""Offline checks for the Windows runtime. No cloud accounts or API keys required."""

import asyncio
import json
import logging
import tempfile
import tomllib
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from agents_last_exam.runtime.cloud import build_provider
from agents_last_exam.runtime.cloud.base import Vm, VmSpec
from agents_last_exam.runtime.guest.pack import pack

HAS_HARBOR = find_spec("harbor") is not None
if HAS_HARBOR:
    from harbor.models.task.config import EnvironmentConfig
    from harbor.models.trial.paths import TrialPaths

    from agents_last_exam.runtime.agents import codex
    from agents_last_exam.runtime.environments import WindowsVmEnvironment
    from agents_last_exam.runtime.plugins import load_plugins
    from agents_last_exam.runtime.vm.collect import Collector
    from agents_last_exam.runtime.vm.cua import ExecResult
    from agents_last_exam.runtime.vm.jobs import JobRunner


class ProviderTests(unittest.TestCase):
    def test_no_implicit_security_group_for_cua(self):
        for vendor in ("volcengine", "tencent"):
            with self.subTest(vendor=vendor):
                net = {
                    "type": "nat",
                    "subnet_id": "subnet-example",
                    "security_group_ids": [],
                }
                if vendor == "tencent":
                    net["vpc_id"] = "vpc-example"
                cloud = build_provider(
                    vendor,
                    {"location": {"region": "test", "zone": "test-a"}, "network": net},
                )
                with self.assertRaisesRegex(ValueError, "security_group_ids"):
                    cloud.validate(VmSpec("test", "image-example", 409600, 4, 16384))


class RecordingPool:
    """A provider loaded through the same import-path API as an external VM pool."""

    label = "test"
    outbound_check = None

    def __init__(self, name):
        self.name = name
        self.release = AsyncMock()

    def validate(self, spec):
        self.spec = spec

    async def acquire(self, spec):
        return Vm(self.name, "10.0.0.12")


@unittest.skipUnless(HAS_HARBOR, "install Harbor to exercise Harbor bindings")
class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    async def test_launch_failure_cleans_up_command_directory(self):
        client = AsyncMock()
        client.powershell.side_effect = [
            ExecResult(1, "", "launch failed"),
            ExecResult(0),
        ]
        runner = JobRunner(client, AsyncMock(), logging.getLogger())
        with self.assertRaisesRegex(RuntimeError, "launch failed"):
            await runner.run("echo hello", cwd="C:/ale", env={"EXAMPLE": "demo"})
        launch, cleanup = client.powershell.await_args_list
        self.assertEqual(launch.kwargs["JobDir"], cleanup.kwargs["Path"])

    async def test_repeated_cancel_waits_for_kill_before_removing_job(self):
        client = AsyncMock()
        polling, killing, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        order = []

        async def poll(*args, **kwargs):
            polling.set()
            await asyncio.Event().wait()

        async def powershell(script, **kwargs):
            if "Runner" not in kwargs and "JobDir" in kwargs:
                killing.set()
                await release.wait()
                order.append("killed")
            elif "Path" in kwargs:
                order.append("removed")
            return ExecResult(0)

        client.exists.side_effect = poll
        client.powershell.side_effect = powershell
        runner = JobRunner(client, AsyncMock(), logging.getLogger())
        job = asyncio.create_task(runner.run("echo hello", cwd="C:/ale", env={}))
        await asyncio.wait_for(polling.wait(), 5)
        job.cancel()
        await asyncio.wait_for(killing.wait(), 5)
        job.cancel()
        await asyncio.sleep(0)
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await job
        self.assertEqual(order, ["killed", "removed"])

    def test_job_template_import_paths(self):
        import re

        from harbor.utils.import_path import import_class

        from agents_last_exam.runtime.agents import WindowsAgent

        template = Path(__file__).parents[1] / "run_agents-last-exam.yaml"
        # Include the commented model example: Harbor ignores it during a dry run.
        paths = re.findall(r"import_path: (\S+)", template.read_text(encoding="utf-8"))
        self.assertEqual(
            [import_class(name, label="entry point") for name in paths],
            [WindowsVmEnvironment, WindowsAgent],
        )

    def make_env(self, **kwargs):
        return WindowsVmEnvironment(
            environment_dir=self.root / "environment",
            environment_name="kicad",
            session_id="kicad-trial",
            trial_paths=TrialPaths(self.root / "trial"),
            task_env_config=EnvironmentConfig(
                os="windows", workdir="C:/ale/pcb", docker_image="cpu-free"
            ),
            provider=f"{__name__}:RecordingPool",
            provider_params={"name": "example"},
            **kwargs,
        )

    async def test_cua_failure_releases_vm_before_propagating(self):
        env = self.make_env(cua={"port": 5010})
        self.assertEqual(env._provider.spec.image, "cpu-free")
        with patch.object(
            env, "_wait_for_cua", side_effect=RuntimeError("unreachable")
        ) as probe:
            with self.assertRaisesRegex(RuntimeError, "unreachable"):
                await env.start(force_build=False)
            probe.assert_awaited_once_with("http://10.0.0.12:5010")
        await env.stop(delete=True)
        env._provider.release.assert_awaited_once_with("example")

    async def test_only_grade_a_complete_submission(self):
        env = self.make_env()
        env._files = AsyncMock()
        env._jobs = AsyncMock()
        env._jobs.run.return_value = ExecResult(0)
        env._files.is_dir.return_value = True
        manifest = env.trial_paths.artifacts_manifest_path
        manifest.parent.mkdir(parents=True, exist_ok=True)
        source = "C:/ale/pcb/output"
        required = {"ALE_REQUIRED_ARTIFACT": source}
        entry = {"type": "directory", "status": "ok", "source": source}
        manifest.write_text(json.dumps([entry, dict(entry, status="failed")]))
        with self.assertRaisesRegex(RuntimeError, "complete artifact"):
            await env.exec("test.bat", env=required)
        manifest.write_text(json.dumps([entry]))
        env._files.is_dir.return_value = False
        with self.assertRaisesRegex(RuntimeError, "not staged"):
            await env.exec("test.bat", env=required)
        env._jobs.run.assert_not_awaited()
        env._files.is_dir.return_value = True
        await env.exec("test.bat", env=required)
        env._jobs.run.assert_awaited_once()

    async def test_stale_directory_cannot_be_reused_on_cleanup_failure(self):
        env = self.make_env()
        env._files = AsyncMock()
        env._jobs = AsyncMock()
        env._files.empty_dirs.return_value = ExecResult(1)
        with self.assertRaisesRegex(RuntimeError, "Could not empty"):
            await env.empty_dirs(["C:/ale/pcb/output"])

    async def test_collection_retries_a_corrupt_transfer_before_release(self):
        guest = self.root / "guest"
        guest.mkdir()
        (guest / "board.kicad_pcb").write_bytes(b"pcb")
        archive, report = self.root / "payload.tar.gz", self.root / "report.json"
        self.assertEqual(pack(str(guest), str(archive), str(report)), 0)
        data = archive.read_bytes()
        client = AsyncMock()
        client.powershell.return_value = ExecResult(0)
        client.read_bytes.side_effect = [bytes(len(data)), data]
        files = AsyncMock()
        files.read_small.return_value = report.read_bytes()
        jobs = AsyncMock()
        jobs.run.return_value = ExecResult(0)
        python = r"C:\Program Files\Python\python.exe"
        env = self.make_env(guest_python=python)
        env._vm = Vm("example", "10.0.0.12")
        env._collector = Collector(
            client, files, jobs, env.logger, python=env.guest_python
        )
        trial = env.trial_paths.trial_dir
        target = trial / "artifacts/output"
        receipt = trial / "collection.json"
        with self.assertLogs(env.logger, level="WARNING"):
            await env.download_dir("C:/ale/pcb/output", target)
        self.assertEqual(client.read_bytes.await_count, 2)
        self.assertEqual((target / "board.kicad_pcb").read_bytes(), b"pcb")
        await env.stop(delete=True)
        env._provider.release.assert_awaited_once_with("example")
        self.assertEqual((target / "board.kicad_pcb").read_bytes(), b"pcb")
        record = json.loads(receipt.read_text())
        self.assertEqual(record["not_collected"], [])
        self.assertEqual(record["collected"][0]["skipped"], [])
        jobs.run.assert_awaited_once()
        self.assertTrue(jobs.run.await_args.args[0].startswith(f'"{python}" '))
        self.assertIn("--vss", jobs.run.await_args.args[0])

    async def test_egress_uses_the_configured_guest_interpreter(self):
        (plugin,) = load_plugins([{"plugin": "egress"}])
        env = self.make_env(guest_python="python.exe")
        session = Mock(
            environment=env,
            model={"base_url": "https://api.openai.com/v1"},
            env={},
            logger=logging.getLogger(),
        )
        with patch.object(env, "exec", return_value=ExecResult(0)) as command:
            await plugin.on_agent_start(session)
            self.assertIn('-GuestPython "python.exe"', command.await_args.args[0])
            self.assertTrue(session.env["HTTPS_PROXY"].startswith("http://127.0.0.1:"))

    def test_codex_uses_cli_defaults_unless_given_a_local_model_entry(self):
        model = {
            "name": "custom",
            "base_url": None,
            "effort": "high",
            "api_key": "not-a-key",
        }
        configs = codex.files(model, codex.PARAMS)
        config = tomllib.loads(configs[codex.HOME + r"\config.toml"])
        self.assertNotIn("model_catalog_json", config)
        self.assertNotIn(model["api_key"], str(configs))
        entry = self.root / "model.json"
        entry.write_text('{"slug":"base"}')
        configs = codex.files(model, {**codex.PARAMS, "model_catalog": str(entry)})
        catalog = json.loads(configs[codex.HOME + r"\model_catalog.json"])
        self.assertEqual(catalog["models"][0]["slug"], "custom")
        self.assertEqual(catalog["models"][0]["default_reasoning_level"], "high")
