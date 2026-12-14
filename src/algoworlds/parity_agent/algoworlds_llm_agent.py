"""Harbor parity agent for AlgoWorlds.

Runs upstream's own model loop (``algoworlds evaluate``'s transports, vendored
verbatim) inside the task container, against the world runtime's MCP tools. It
takes the same model-profile fields as an upstream ``--model-config`` file, so
both sides of parity can be launched from one profile.

Usage::

    PYTHONPATH=src/algoworlds/parity_agent harbor run -p datasets/algoworlds \\
        --agent-import-path algoworlds_llm_agent:AlgoWorldsLLMAgent \\
        -m openai/gpt-5-mini --ak transport=openai_responses
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any

from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import ApiError, BaseInstalledAgent, NonZeroAgentExitCodeError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.task.config import MCPServerConfig

AGENT_DIR = Path(__file__).resolve().parent
REMOTE_DIR = "/opt/algoworlds-llm-agent"
RUNNER = "run_algoworlds_llm_agent.py"
PROVIDERS = "algoworlds_providers.py"
SUMMARY_FILENAME = "algoworlds-llm-agent-summary.json"
# Name of the world's MCP server in the generated tasks (adapter.MCP_SERVER_NAME).
MCP_SERVER_NAME = "world"
DEFAULT_VERSION = "1.0"
# Same SDK ranges as upstream's pyproject (openai>=1.66,<3; anthropic>=0.109,<1),
# pinned so both parity sides install identical clients.
PIP_REQUIREMENTS = ("openai==2.54.0", "anthropic==0.125.0", "mcp==1.25.0")
DEFAULT_API_KEY_ENV = {
    "openai_responses": "OPENAI_API_KEY",
    "openai_chat_completions": "OPENAI_API_KEY",
    "anthropic_messages": "ANTHROPIC_API_KEY",
}
DEFAULT_BASE_URL_ENV = {
    "openai_responses": "OPENAI_BASE_URL",
    "openai_chat_completions": "OPENAI_BASE_URL",
    "anthropic_messages": "ANTHROPIC_BASE_URL",
}


class AlgoWorldsLLMAgent(BaseInstalledAgent):
    # reasoning_effort: also settable with Harbor's --effort. The API endpoint is
    # `api_base_url` because `base_url` is reserved for Harbor's model routing.
    capabilities = AgentCapabilities(mcp_servers=True, reasoning_effort=True)

    def __init__(
        self,
        *args: Any,
        transport: str = "openai_responses",
        api_key_env: str | None = None,
        api_base_url: str | None = None,
        max_output_tokens: int = 16384,
        temperature: float | None = None,
        reasoning_effort: str | None = None,
        extra_parameters_json: str | None = None,
        max_turns: int = 128,
        request_timeout_sec: float = 1200.0,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        if transport not in DEFAULT_API_KEY_ENV:
            raise ValueError(f"transport must be one of {sorted(DEFAULT_API_KEY_ENV)}")
        self._transport = transport
        self._api_key_env = api_key_env or DEFAULT_API_KEY_ENV[transport]
        self._api_base_url = api_base_url
        self._max_output_tokens = int(max_output_tokens)
        self._temperature = None if temperature is None else float(temperature)
        self._reasoning_effort = reasoning_effort
        self._extra_parameters = json.loads(extra_parameters_json) if extra_parameters_json else {}
        self._max_turns = int(max_turns)
        self._request_timeout_sec = float(request_timeout_sec)

    @staticmethod
    def name() -> str:
        return "algoworlds-llm-agent"

    def version(self) -> str | None:
        return self._version or DEFAULT_VERSION

    async def install(self, environment: BaseEnvironment) -> None:
        await self.exec_as_root(
            environment,
            command="python3 -m pip install --no-cache-dir " + " ".join(PIP_REQUIREMENTS),
        )
        await self.exec_as_root(environment, command=f"mkdir -p {REMOTE_DIR}")
        for filename in (RUNNER, PROVIDERS):
            await environment.upload_file(AGENT_DIR / filename, f"{REMOTE_DIR}/{filename}")

    def _runtime_server(self) -> MCPServerConfig:
        servers = [s for s in self.mcp_servers if s.name == MCP_SERVER_NAME]
        if len(servers) != 1 or servers[0].transport != "streamable-http" or not servers[0].url:
            raise ValueError(
                f"AlgoWorldsLLMAgent needs the task's streamable-http MCP server {MCP_SERVER_NAME!r}"
            )
        return servers[0]

    def _model_config(self) -> dict[str, Any]:
        if not self.model_name:
            raise ValueError("model_name is required for AlgoWorldsLLMAgent")
        model = self.model_name.split("/", 1)[1] if "/" in self.model_name else self.model_name
        base_url = self._api_base_url or self._get_env(DEFAULT_BASE_URL_ENV[self._transport])
        config: dict[str, Any] = {
            "label": f"harbor-{model}",
            "transport": self._transport,
            "model": model,
            "api_key_env": self._api_key_env,
            "max_output_tokens": self._max_output_tokens,
            "extra_parameters": self._extra_parameters,
        }
        if base_url:
            config["base_url"] = base_url
        if self._temperature is not None:
            config["temperature"] = self._temperature
        if self._reasoning_effort is not None:
            config["reasoning_effort"] = self._reasoning_effort
        return config

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        server = self._runtime_server()
        status_url = server.url.rsplit("/mcp", 1)[0] + "/status"

        config_copy = self.logs_dir / "algoworlds-model-config.json"
        config_copy.write_text(json.dumps(self._model_config(), indent=1), encoding="utf-8")
        instruction_copy = self.logs_dir / "algoworlds-instruction.md"
        instruction_copy.write_text(instruction, encoding="utf-8")
        await environment.upload_file(config_copy, f"{REMOTE_DIR}/model-config.json")
        await environment.upload_file(instruction_copy, f"{REMOTE_DIR}/instruction.md")

        env = {}
        api_key = self._get_env(self._api_key_env)
        if api_key:
            env[self._api_key_env] = api_key

        command = " ".join(
            [
                "python3",
                f"{REMOTE_DIR}/{RUNNER}",
                "--model-config",
                f"{REMOTE_DIR}/model-config.json",
                "--instruction-file",
                f"{REMOTE_DIR}/instruction.md",
                "--mcp-url",
                shlex.quote(server.url),
                "--status-url",
                shlex.quote(status_url),
                "--max-turns",
                str(self._max_turns),
                "--timeout",
                str(self._request_timeout_sec),
                "--summary-path",
                f"/logs/agent/{SUMMARY_FILENAME}",
            ]
        )
        try:
            await self.exec_as_agent(
                environment,
                command=f"set -o pipefail; {command} 2>&1 | tee /logs/agent/algoworlds-llm-agent.txt",
                env=env,
            )
        except NonZeroAgentExitCodeError as exc:
            # Like upstream, a provider or runtime failure is an infrastructure
            # error, not the model's result. Harbor counts a plain non-zero exit
            # as a valid reward, so report it as an API error, which Harbor
            # treats as a trial without a valid reward.
            # Read the summary in the container: not every environment mounts
            # the agent log directory on the host while the trial runs.
            result = await environment.exec(f"cat /logs/agent/{SUMMARY_FILENAME}")
            summary = _parse_summary(result.stdout if result.return_code == 0 else None)
            if summary is not None and summary.get("status") == "infrastructure_error":
                raise ApiError(f"infrastructure error: {summary.get('error')}") from exc
            raise

    def populate_context_post_run(self, context: AgentContext) -> None:
        summary_path = self.logs_dir / SUMMARY_FILENAME
        if summary_path.is_file():
            summary = _parse_summary(summary_path.read_text(encoding="utf-8"))
            if summary is not None:
                context.metadata = summary


def _parse_summary(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    try:
        summary = json.loads(text)
    except json.JSONDecodeError:
        return None
    return summary if isinstance(summary, dict) else None
