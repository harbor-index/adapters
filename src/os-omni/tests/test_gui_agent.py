"""Run the host loop with a fake desktop and no model service."""

import importlib.util
import json
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from os_omni.adapter import TEMPLATE


def module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


policy = module(TEMPLATE / "environment/gui_policy.py", "gui_policy")


class GuiPolicyTests(unittest.TestCase):
    def test_supported_actions(self):
        policy.check_code(
            "import pyautogui, time\nfor i in range(3):\n"
            "    pyautogui.click(12, 55)\n    time.sleep(0.5)"
        )

    def test_disallow_non_gui_code(self):
        for text in [
            "import os",
            "open('file')",
            "pyautogui.screenshot()",
            "time.time()",
            "from time import sleep",
        ]:
            with self.subTest(text=text), self.assertRaises((ValueError, TypeError)):
                policy.check_code(text)


class GuiAgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # The generation-only package does not depend on Harbor or the upstream client.
        with patch.dict(
            sys.modules, {"harbor.agents.base": SimpleNamespace(BaseAgent=object)}
        ):
            self.bridge = module(TEMPLATE.parent / "agent.py", "os_omni.agent")
        self.agent = self.bridge.OSOmniAgent.__new__(self.bridge.OSOmniAgent)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.agent.logs_dir = Path(tmp.name)
        self.agent.model_name = "offline"
        self.env = SimpleNamespace(
            exec=AsyncMock(
                return_value=SimpleNamespace(
                    return_code=0, stdout='{"width":1920,"height":1080}', stderr=""
                )
            ),
            download_file=AsyncMock(
                side_effect=lambda _, path: path.write_bytes(b"frame")
            ),
        )
        self.context = SimpleNamespace()
        self.planner = Mock()
        self.enterContext(
            patch.object(
                self.bridge, "make_planner", return_value=(Mock(), self.planner)
            )
        )
        self.enterContext(patch.object(self.bridge, "screen_ready", return_value=True))
        self.enterContext(
            patch.object(self.bridge.asyncio, "sleep", new_callable=AsyncMock)
        )

    async def run_episode(self):
        await self.agent.run("Test", self.env, self.context)

    async def test_stop_after_300_steps(self):
        self.planner.decide.return_value = SimpleNamespace(
            parse_success=True, action={"type": "wait", "ms": 1000}
        )
        await self.run_episode()
        self.assertEqual(self.planner.decide.call_count, 300)
        self.assertEqual(self.context.metadata["stop"], "limit")

    async def test_provider_denial_is_not_an_agent_failure(self):
        self.planner.decide.return_value = SimpleNamespace(
            parse_success=False,
            error="missing_python_code_block",
            raw_response="Upgrade your plan to continue\n",
        )
        with self.assertRaisesRegex(RuntimeError, "plan unavailable"):
            await self.run_episode()
        self.planner.decide.assert_called_once()
        self.assertEqual(self.context.metadata["stop"], "provider_error")

    async def test_only_screenshot_and_gui_actions(self):
        code = """pyautogui.write("it's done")"""
        self.planner.decide.side_effect = [
            SimpleNamespace(
                parse_success=True,
                action={"type": "python_code", "code": code, "reflection": "omit"},
            ),
            SimpleNamespace(parse_success=True, action={"type": "fail"}),
        ]
        await self.run_episode()
        self.assertEqual(self.context.metadata["stop"], "fail")
        calls = self.env.exec.call_args_list
        self.assertTrue(all(c.kwargs["user"] == "osomni-agent" for c in calls))
        commands = [shlex.split(c.kwargs["command"]) for c in calls]
        self.assertEqual(
            [cmd[1] for cmd in commands],
            ["screenshot", "screenshot", "action", "screenshot"],
        )
        self.assertEqual(
            json.loads(commands[2][2]), {"type": "python_code", "code": code}
        )
