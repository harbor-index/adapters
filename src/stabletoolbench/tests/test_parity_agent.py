"""Optional Harbor API check, with an in-process tool environment and no network."""
import json
import os
from pathlib import Path
import shlex
import time
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from stabletoolbench.adapter import TEMPLATE, definitions
from test_parity import FakeNative, ScriptedModel, message, broker_type

try:
    from harbor.models.agent.context import AgentContext
    from stabletoolbench.parity_agent import StableToolBenchParityAgent
except ImportError:
    StableToolBenchParityAgent = None


@unittest.skipIf(StableToolBenchParityAgent is None, "Install Harbor to check its custom-agent seam")
class HarborSeamTests(unittest.IsolatedAsyncioTestCase):
    async def test_driver_through_harbor_exec(self):
        native = FakeNative()
        controller_records = []

        class OfflineEnvironment:
            async def service_exec(self, command, service, timeout_sec):
                assert service == "broker"
                state, remaining = shlex.split(command)[-2:]
                controller_records.append(json.loads(state))
                controller.write_text(json.dumps({**controller_records[-1],
                    "deadline_monotonic": time.monotonic() + float(remaining)}))
                return SimpleNamespace(return_code=0, stdout="", stderr="")

            async def exec(self, command, timeout_sec):
                assert isinstance(timeout_sec, int)
                argv = shlex.split(command)
                if argv == ["stb-tool", "list"]:
                    data = {"query_id": 608, "query": native.input_description,
                            "task_description": native.task_description, "tools": native.functions}
                else:
                    assert argv[:2] == ["stb-tool", "turn"]
                    data = trial.turn(json.loads(argv[2]))
                return SimpleNamespace(return_code=0, stdout=json.dumps(data), stderr="")

        with TemporaryDirectory() as directory:
            controller = Path(directory) / "controller.json"
            trial = broker_type(controller)({"query_id": 608, "query": native.input_description}, native)
            agent = StableToolBenchParityAgent(logs_dir=Path(directory),
                                               upstream_dir=os.environ["STB_UPSTREAM_DIR"],
                                               model_name="offline-scripted")
            environment = OfflineEnvironment()
            context = AgentContext()
            model = ScriptedModel([message()] * 25)
            with patch.dict(os.environ, {"STB_AGENT_MODEL": "offline-scripted"}), patch(
                    "stabletoolbench.parity_agent.ChatCompletions", return_value=model):
                await agent.setup(environment)
                await agent.run("CLI instructions are not the native prompt", environment, context)
            self.assertTrue(trial.controlled)
            self.assertEqual(context.metadata["final_depth"], 50)
            self.assertEqual(context.metadata["stop_reason"], "max_depth")
            self.assertEqual(context.metadata["tool_calls"], 25)
            self.assertEqual(len(native.calls), 25)
            self.assertEqual(context.n_input_tokens, 0)
            self.assertEqual([r["execution_status"] for r in controller_records], ["running", "completed"])


if __name__ == "__main__":
    unittest.main()
