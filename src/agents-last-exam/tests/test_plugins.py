"""Offline lifecycle checks using the public CLI loader and a simulated guest."""

import hashlib
import json
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agents_last_exam.runtime.plugins import Plugin

HAS_HARBOR = find_spec("harbor") is not None
if HAS_HARBOR:
    from harbor.cli.job_plugins import attach_job_plugins, plugin_configs_from_cli

    from agents_last_exam.runtime.agents import WindowsAgent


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
        # The normal CLI owns one job per process. Keep tests independent.
        active = patch("agents_last_exam.runtime.plugins.base._active", [])
        active.start()
        self.addCleanup(active.stop)

    async def attach(self, entries):
        configs = plugin_configs_from_cli(
            ["agents_last_exam.runtime.plugins:Plugins"],
            ["plugins=" + json.dumps(entries)],
        )
        job = SimpleNamespace(on_trial_ended=self.hooks.append)
        await attach_job_plugins(job, configs)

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
        with patch.object(sys, "path", sys.path.copy()), patch.dict(sys.modules):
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
