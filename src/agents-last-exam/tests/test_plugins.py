"""Offline agent hooks and Harbor job plugins against a simulated guest."""

import asyncio
import hashlib
import json
import os
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agents_last_exam.runtime.config import load_class
from agents_last_exam.runtime.plugins import Plugin

HAS_HARBOR = find_spec("harbor") is not None
if HAS_HARBOR:
    from harbor.agents.factory import AgentFactory
    from harbor.models.trial.config import AgentConfig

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
        self.enterContext(patch.dict(os.environ, ALE_AGENT_API_KEY="offline-dummy-key"))
        self.vm = SimpleNamespace(
            events=[],
            upload_file=AsyncMock(),
            ensure_dirs=AsyncMock(),
            exec=AsyncMock(return_value=SimpleNamespace(return_code=0)),
        )

    def agent(self, model_name="override", base_url=None, env=None, **kwargs):
        config = AgentConfig(
            import_path="agents_last_exam.runtime.agents:WindowsAgent",
            model_name=model_name,
            base_url=base_url,
            env=env or {},
            model_api_key_name="ALE_AGENT_API_KEY",
            kwargs={"harness": "codex", **kwargs},
        )
        AgentFactory.run_preflight(config)
        return AgentFactory.create_agent_from_config(
            config, logs_dir=self.trial / "agent"
        )

    async def test_native_connection_only_passes_key_to_harness(self):
        for harness, key in (
            ("codex", "ALE_CODEX_API_KEY"),
            ("claude-code", "ANTHROPIC_AUTH_TOKEN"),
        ):
            with self.subTest(harness=harness):
                agent = self.agent(harness=harness)
                self.assertTrue(agent.capabilities.windows and agent.capabilities.atif)
                self.assertNotIn("ALE_AGENT_API_KEY", agent.extra_env)
                await agent.setup(self.vm)
                self.assertNotIn("offline-dummy-key", repr(agent._session))
                await agent.run("test", self.vm, None)
                launch, *copies = self.vm.exec.await_args_list
                self.assertIn('--model "override"', launch.args[0])
                self.assertEqual(launch.kwargs["env"][key], "offline-dummy-key")
                if harness == "claude-code":
                    self.assertEqual(
                        launch.kwargs["env"]["ANTHROPIC_BASE_URL"],
                        claude_code.DEFAULT_BASE_URL,
                    )
                self.assertNotIn("offline-dummy-key", repr(copies))
                self.vm.exec.reset_mock()

    def test_provider_routing_matches_harbor_and_scoped_key_is_not_forwarded(self):
        model = "openrouter/vendor/model"
        with patch.dict(os.environ, clear=True, ALE_AGENT_API_KEY="dummy"):
            with self.assertRaisesRegex(ValueError, "base_url"):
                self.agent(model)
            with self.assertRaisesRegex(ValueError, "HTTPS"):
                self.agent(model, "http://example.org")
            agent = self.agent(
                model, "https://example.org", {"ALE_AGENT_API_KEY": "scoped"}
            )
        self.assertEqual(agent._model["name"], "vendor/model")
        self.assertEqual(agent._model["base_url"], "https://example.org")
        self.assertEqual(agent._api_key, "scoped")
        self.assertNotIn("ALE_AGENT_API_KEY", agent.extra_env)

    def test_preflight_rejects_legacy_inline_secrets(self):
        with self.assertRaisesRegex(ValueError, "Unknown option") as error:
            self.agent(model={"api_key": "inline-secret"})
        self.assertNotIn("inline-secret", str(error.exception))
        with self.assertRaisesRegex(ValueError, "model_api_key_name"):
            WindowsAgent(logs_dir=self.trial, model_name="demo", harness="codex")

    async def test_model_endpoint_checked_after_setup_hooks(self):
        for url in ("http://example.com", "https://user@example.com"):
            agent = self.agent()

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
        agent = self.agent(
            plugins=[
                {"plugin": f"{__name__}:Trace", "plugin_params": {"label": "A"}},
                {"plugin": f"{__name__}:Trace", "enabled": False},
                {
                    "plugin": f"{__name__}:Trace",
                    "plugin_params": {"label": "B", "fail": fail_start},
                },
            ]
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

    async def test_agent_hooks_are_not_shared_or_abandoned_on_cancellation(self):
        entries = [{"plugin": f"{__name__}:Trace", "plugin_params": {"label": "one"}}]
        agent = self.agent(plugins=entries)
        self.assertIsNot(agent._plugins[0], self.agent(plugins=entries)._plugins[0])
        self.assertEqual(self.agent()._plugins, [])
        await agent.setup(self.vm)
        stopping, release = asyncio.Event(), asyncio.Event()

        async def stop(session):
            stopping.set()
            await release.wait()
            session.environment.events.append("finished")

        agent._plugins[0].on_agent_stop = stop
        task = asyncio.create_task(agent.run("test", self.vm, None))
        await asyncio.wait_for(stopping.wait(), 5)
        task.cancel()
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.vm.events[-1], "finished")

    async def test_stuck_stop_does_not_block_other_hooks_or_log_collection(self):
        entries = [
            {"plugin": f"{__name__}:Trace", "plugin_params": {"label": label}}
            for label in "AB"
        ]
        agent = self.agent(plugins=entries)
        await agent.setup(self.vm)
        agent._plugins[-1].on_agent_stop = lambda _: asyncio.Event().wait()
        with (
            patch("agents_last_exam.runtime.agents.windows._STOP_TIMEOUT", 0),
            self.assertLogs(agent.logger),
            self.assertRaises(TimeoutError),
        ):
            await agent.run("test", self.vm, None)
        self.assertEqual(self.vm.events[-1], "stop A")
        self.assertEqual(self.vm.exec.await_count, 3)

    async def test_receipt_uses_native_harbor_trial_event(self):
        from harbor.cli.job_plugins import attach_job_plugin, finalize_job_plugins

        hooks = []
        job = SimpleNamespace(on_trial_ended=hooks.append)
        with patch.object(
            sys, "path", [str(Path(__file__).parents[1] / "examples"), *sys.path]
        ):
            plugin = await attach_job_plugin(job, "board_receipt:BoardReceipt")
        self.addAsyncCleanup(finalize_job_plugins, [plugin], None)
        result = self.trial / "result.json"
        result.write_text("{}", encoding="utf-8")
        config = SimpleNamespace(
            trials_dir=self.trial.parent, trial_name=self.trial.name
        )
        event = SimpleNamespace(
            config=config, task_name="pcb", trial_name=config.trial_name
        )
        (ended,) = hooks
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
