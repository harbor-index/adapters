"""Host-side Harbor custom agent using the pinned upstream model policy."""

import json
import os
import shlex
import tempfile
from pathlib import Path
from types import SimpleNamespace

from harbor.agents.base import BaseAgent
from pinned import load_upstream
from test_api import Trial


class StressWebNoteAgent(BaseAgent):
    @staticmethod
    def name():
        return "stressweb-note"

    def version(self):
        return "be52dbf"

    async def setup(self, environment):
        self.policy_class = load_upstream()
        if self.model_name != os.environ["STRESSWEB_MODEL"]:
            raise ValueError("Harbor's model must match STRESSWEB_MODEL exactly")

    async def observe(self, environment, local, step, refresh):
        # One controller observation includes both DOM and screenshot. File
        # transfer avoids truncation under the CLI's stdout limit.
        remote = "/tmp/note-observation.json"
        flag = " --refresh" if refresh else ""
        result = await environment.exec(f"browser snapshot{flag} > {remote}", timeout_sec=90)
        if result.return_code:
            raise RuntimeError("Browser observation failed")
        target = local / "observation.json"
        await environment.download_file(remote, target)
        observation = json.loads(target.read_text())
        if observation["steps"] != step:
            raise RuntimeError("Browser observation is out of sequence")
        return observation

    async def run(self, instruction, environment, context):
        query = instruction.strip().splitlines()[0]
        viewport = SimpleNamespace(viewport_width=1920, viewport_height=1080)
        policy = self.policy_class(
            viewport, self.model_name, max_steps=100, use_dom=True, result_dir=str(self.logs_dir)
        )
        trial = Trial(policy, self.model_name, self.logs_dir, "harbor")
        parse_failures = 0
        async with trial.watch() as record:
            with tempfile.TemporaryDirectory(dir=self.logs_dir) as tmp:
                local = Path(tmp)
                while policy.current_step < policy.max_steps:
                    observation = await self.observe(
                        environment, local, policy.current_step, parse_failures > 0
                    )
                    policy.observation_history.append(observation)
                    action = await policy.get_next_action(observation, query)
                    kind = action["action_type"]
                    if kind == "PARSE_ERROR":
                        parse_failures += 1
                        if parse_failures < 3:
                            continue
                        record["reason"] = "parse_error"
                        break
                    parse_failures = 0
                    if kind == "FAIL" and str(
                        action.get("parameters", {}).get("reason", "")
                    ).startswith("API call failed:"):
                        raise RuntimeError("Model API failed")
                    command = "browser act " + shlex.quote(json.dumps(action))
                    response = await environment.exec(command, timeout_sec=210)
                    if response.return_code not in (0, 1):
                        raise RuntimeError("Browser transport failed")
                    try:
                        result = json.loads(response.stdout or "")
                    except ValueError:
                        raise RuntimeError("Browser transport failed") from None
                    policy.action_history.append(
                        {"step": policy.current_step, "action": action, "result": result}
                    )
                    policy.current_step += 1
                    context.metadata = {"steps": policy.current_step, "last_action": kind}
                    (self.logs_dir / "actions.json").write_text(json.dumps(policy.action_history))
                    if kind in ("DONE", "FAIL"):
                        if not result.get("success"):
                            raise RuntimeError("Browser did not acknowledge terminal action")
                        record["reason"] = kind.lower()
                        break
                else:
                    record["reason"] = "max_steps"
