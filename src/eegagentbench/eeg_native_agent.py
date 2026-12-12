"""Harbor agent that runs the original EEGAgentBench agent (used for parity).

    harbor run -p datasets/eegagentbench-parity \
        --agent-import-path eeg_native_agent:EegNativeAgent \
        --ak agent_config=parity/deepseek.yaml

`agent_config` is the same upstream agent YAML passed to `eeg-bench run` on the
original side. The API key named by its `api_key_env` is passed through from the host.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any

import yaml
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import BaseInstalledAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

RUNNER = "run_eeg_native_agent.py"
REMOTE_RUNNER = f"/installed-agent/{RUNNER}"
REMOTE_CONFIG = "/installed-agent/eeg_agent.yaml"


class EegNativeAgent(BaseInstalledAgent):
    capabilities = AgentCapabilities(mcp_servers=True)

    def __init__(self, *args: Any, agent_config: str | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not agent_config:
            raise ValueError("pass the upstream agent YAML with --ak agent_config=<path>")
        self._agent_config = Path(agent_config)
        cfg = yaml.safe_load(self._agent_config.read_text(encoding="utf-8"))
        self._key_env = (cfg.get("agent", cfg) or {}).get("api_key_env") or "OPENAI_API_KEY"

    @staticmethod
    def name() -> str:
        return "eeg-native-agent"

    def version(self) -> str | None:
        return "279601a3"

    async def install(self, environment: BaseEnvironment) -> None:
        # eeg_agent_bench and the MCP client are already in the task image.
        await environment.upload_file(Path(__file__).with_name(RUNNER), REMOTE_RUNNER)

    async def configure(self, environment: BaseEnvironment) -> None:
        await environment.upload_file(self._agent_config, REMOTE_CONFIG)

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        servers = [s for s in self.mcp_servers if s.name == "eeg-tools"]
        if len(servers) != 1 or not servers[0].url:
            raise ValueError("the task must configure the eeg-tools MCP server")
        key = self._get_env(self._key_env)
        env = {self._key_env: key} if key else {}
        command = " ".join([
            "python3", REMOTE_RUNNER,
            "--agent-config", REMOTE_CONFIG,
            "--mcp-url", shlex.quote(servers[0].url),
        ])
        # A non-zero exit (an infrastructure failure upstream would rerun) fails the trial.
        await self.exec_as_agent(environment, command=command, env=env)

    def populate_context_post_run(self, context: AgentContext) -> None:
        path = self.logs_dir / "eeg-native-run.json"
        if path.exists():
            usage = json.loads(path.read_text(encoding="utf-8")).get("usage") or {}
            context.n_input_tokens = usage.get("prompt_tokens")
            context.n_output_tokens = usage.get("completion_tokens")
