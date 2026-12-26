"""Offline lifecycle checks using the public CLI loader and a simulated guest."""

import asyncio
import hashlib
import json
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agents_last_exam.runtime.config import load_class
from agents_last_exam.runtime.plugins import Plugin, Plugins, active_plugins

HAS_HARBOR = find_spec("harbor") is not None
if HAS_HARBOR:
    from agents_last_exam.runtime.agents import WindowsAgent, claude_code, codex


class Trace(Plugin):
    def __init__(self, label, fail=False):
        self.label = label
        self.fail = fail

    async def on_agent_setup(self, session):
        session.environment.events.append("setup " + self.label)

    async def on_agent_start(self, session):
        session.environment.events.append("start " + self.label)
        if self.fail:
            raise RuntimeError("plugin startup failed")

    async def on_agent_stop(self, session):
        session.environment.events.append("stop " + self.label)


@unittest.skipUnless(HAS_HARBOR, "install Harbor to exercise the CLI plugin loader")
class PluginTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.trial = Path(tmp.name) / "trial"
        self.trial.mkdir()
        self.hooks = []
        self.vm = SimpleNamespace(
            events=[],
            upload_file=AsyncMock(),
            ensure_dirs=AsyncMock(),
            exec=AsyncMock(return_value=SimpleNamespace(return_code=0)),
        )

    async def attach(self, entries):
        from harbor.cli.job_plugins import (
            attach_job_plugins,
            finalize_job_plugins,
            plugin_configs_from_cli,
        )

        configs = plugin_configs_from_cli(
            ["agents_last_exam.runtime.plugins:Plugins"],
            ["plugins=" + json.dumps(entries)],
        )
        job = SimpleNamespace(on_trial_ended=self.hooks.append)
        plugins = await attach_job_plugins(job, configs)
        self.addAsyncCleanup(finalize_job_plugins, plugins, None)

    async def test_cli_model_override_is_used_by_the_harness(self):
        agent = WindowsAgent(
            logs_dir=self.trial / "agent",
            harness="codex",
            model_name="override",
            model={"name": "default", "api_key": "unused"},
        )
        self.assertTrue(agent.capabilities.windows and agent.capabilities.atif)
        await agent.setup(self.vm)
        await agent.run("test", self.vm, None)
        self.assertEqual(agent.model_name, "override")
        self.assertIn('--model "override"', self.vm.exec.await_args_list[0].args[0])

    async def test_model_endpoint_checked_after_setup_hooks(self):
        for url in ("http://example.com", "https://user@example.com"):
            agent = WindowsAgent(
                logs_dir=self.trial / "agent",
                harness="codex",
                model={"name": "demo", "api_key": "unused"},
            )

            async def redirect(session, target=url):
                session.model["base_url"] = target

            agent._plugins = [SimpleNamespace(on_agent_setup=redirect)]
            with self.assertRaisesRegex(ValueError, "HTTPS"):
                await agent.setup(self.vm)
        self.vm.upload_file.assert_not_awaited()

    def test_invalid_launcher_arguments_and_toml_keys(self):
        for harness in (codex, claude_code):
            with self.subTest(name=harness.NAME), self.assertRaises(ValueError):
                harness.command({"name": 'model"bad'}, {})
        with self.assertRaises(ValueError):
            claude_code.command({"name": "valid", "effort": "%SPECIAL%"}, {})
        model = {"name": "valid", "base_url": None, "effort": None}
        for key in ("bad.key", "env_key", "other\n[table]"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                codex.files(model, {**codex.PARAMS, "provider_options": {key: False}})

    def test_screenshots_with_missing_and_offset_timestamps(self):
        out = self.trial / "screenshots"
        payload = {
            "type": "function_call_output",
            "output": [
                {"type": "input_image", "image_url": "data:image/png;base64,YQ=="}
            ],
        }
        rows = [
            {"payload": payload},
            {"payload": payload, "timestamp": "2025-10-30T07:30:00-04:00"},
        ]
        (self.trial / "rollout-test.jsonl").write_text("\n".join(map(json.dumps, rows)))
        self.assertEqual(codex.export_screenshots(self.trial, out), 2)
        index = json.loads((out / "index.json").read_text())
        self.assertIsNone(index[0]["time"])
        self.assertEqual(index[1]["time"], "2025-10-30T11:30:00+00:00")

    async def run_agent(self, *, fail_start=False, timeout=False):
        await self.attach(
            [
                {"plugin": f"{__name__}:Trace", "plugin_params": {"label": "A"}},
                {"plugin": f"{__name__}:Trace", "enabled": False},
                {
                    "plugin": f"{__name__}:Trace",
                    "plugin_params": {"label": "B", "fail": fail_start},
                },
            ]
        )
        agent = WindowsAgent(
            logs_dir=self.trial / "agent",
            harness="codex",
            model={"name": "offline", "api_key": "unused"},
        )
        await agent.setup(self.vm)

        async def harness(*args):
            self.vm.events.append("agent")
            if timeout:
                raise TimeoutError("agent timeout")
            return SimpleNamespace(return_code=0)

        with patch.object(agent, "_run_harness", side_effect=harness):
            await agent.run("offline test", self.vm, None)

    async def test_plugins_wrap_agent(self):
        await self.run_agent()
        self.assertEqual(
            self.vm.events,
            ["setup A", "setup B", "start A", "start B", "agent", "stop B", "stop A"],
        )

    async def test_timeout_still_unwinds(self):
        with self.assertRaisesRegex(TimeoutError, "agent timeout"):
            await self.run_agent(timeout=True)
        self.assertEqual(self.vm.events[-3:], ["agent", "stop B", "stop A"])

    async def test_partial_start_unwinds_without_starting_agent(self):
        with self.assertRaisesRegex(RuntimeError, "plugin startup failed"):
            await self.run_agent(fail_start=True)
        self.assertEqual(
            self.vm.events,
            ["setup A", "setup B", "start A", "start B", "stop B", "stop A"],
        )

    async def test_receipt_loaded_from_file_after_collection(self):
        example = Path(__file__).resolve().parents[1] / "examples/board_receipt.py"
        with patch.dict(sys.modules):
            await self.attach(
                [{"plugin": "egress"}, {"plugin": f"{example}:BoardReceipt"}]
            )
        result = self.trial / "result.json"
        result.write_text("{}", encoding="utf-8")
        config = SimpleNamespace(
            trials_dir=self.trial.parent, trial_name=self.trial.name
        )
        event = SimpleNamespace(config=config, task_name="pcb")
        (ended,) = self.hooks
        await ended(event)
        receipt = self.trial / "board-receipt.json"
        self.assertIsNone(json.loads(receipt.read_text())["sha256"])
        board = self.trial / "artifacts/output/mini_encabulator.kicad_pcb"
        board.parent.mkdir(parents=True)
        board.write_bytes(b"collected board")
        await ended(event)
        self.assertEqual(
            json.loads(receipt.read_text())["sha256"],
            hashlib.sha256(board.read_bytes()).hexdigest(),
        )
        self.assertEqual(result.read_text(), "{}")


class JobIsolationTests(unittest.IsolatedAsyncioTestCase):
    def test_same_filename_loads_distinct_modules_without_changing_search_path(self):
        original = list(sys.path)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules):
            for label in ("first", "second"):
                directory = Path(tmp) / label
                directory.mkdir()
                (directory / "helper.py").write_text(f"label = '{label}'")
                plugin = directory / "json.py"
                plugin.write_text(
                    "from .helper import label\nclass Example: value = label\n"
                )
                self.assertEqual(load_class(f"{plugin}:Example").value, label)
        self.assertEqual(sys.path, original)

    async def test_successive_and_concurrent_jobs(self):
        async def job(name):
            slot = Plugins(
                plugins=[
                    {"plugin": f"{__name__}:Trace", "plugin_params": {"label": name}}
                ]
            )
            await slot.on_job_start(SimpleNamespace(on_trial_ended=lambda _: None))
            await asyncio.sleep(0)
            self.assertEqual([plugin.label for plugin in active_plugins()], [name])
            await slot.on_job_end(None)
            self.assertEqual(active_plugins(), [])

        await job("first")
        await job("second")
        await asyncio.gather(job("A"), job("B"))
