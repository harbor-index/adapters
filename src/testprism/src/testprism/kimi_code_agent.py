"""Run Kimi Code with the native TestPrism configuration and system prompt."""

import json
import os
import shlex
import uuid
from typing import Literal

from .node_agent import install_npm_agent

_MODEL_ALIAS = "testprism/default"
_MAX_CONTEXT_SIZE = 262144
_CONTAINER_KIMI_CODE_HOME = "/tmp/testprism-kimi-home"
_INSTALL_PREFIX = "/opt/testprism-kimi"
_KIMI = f"{_INSTALL_PREFIX}/kimi"
_SYSTEM_AGENT_FILE = "testprism-system-agent.md"
_SYSTEM_AGENT_HEADER = (
    "---\n"
    "name: testprism-system\n"
    "description: TestPrism system prompt bridge for Kimi Code\n"
    "---\n\n"
)
_APPEND_PREFIX = "${base_prompt}\n\n"


def normalize_model_name(model_name: str | None) -> str:
    name = (model_name or "").split("/")[-1].strip()
    if not name:
        raise ValueError("model_name must be provided for kimi-code")
    return name


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).replace("\x7f", r"\u007f")


def build_config_toml(
    model_name: str,
    *,
    base_url: str | None = None,
    max_context_size: int = _MAX_CONTEXT_SIZE,
    reasoning_level: str | None = None,
) -> str:
    lines = [
        f'default_model = "{_MODEL_ALIAS}"',
        'default_permission_mode = "auto"',
        "telemetry = false",
        "",
        "[providers.testprism]",
        'type = "kimi"',
        'api_key = "${KIMI_API_KEY}"',
    ]
    if base_url is not None:
        lines.append(f"base_url = {_toml_string(base_url)}")
    lines.extend([
        "",
        f'[models."{_MODEL_ALIAS}"]',
        'provider = "testprism"',
        f"model = {_toml_string(normalize_model_name(model_name))}",
        f"max_context_size = {max_context_size}",
        'capabilities = [ "thinking", "tool_use" ]',
    ])
    if effort := (reasoning_level or "").strip():
        lines.extend(["", "[thinking]", "enabled = true", f"effort = {_toml_string(effort)}"])
    return "\n".join(lines) + "\n"


def _system_agent_prefix(mode: str) -> str:
    if mode not in {"replace", "append"}:
        raise ValueError(f"Unknown system prompt mode: {mode}")
    return _SYSTEM_AGENT_HEADER + (_APPEND_PREFIX if mode == "append" else "")


def render_system_agent_markdown(system_prompt: str, mode: str = "replace") -> str:
    prefix = _system_agent_prefix(mode)
    body = system_prompt.strip()
    if not body:
        raise ValueError("System prompt must not be empty")
    return f"{prefix}{body}\n"


try:
    from harbor.agents.installed.base import with_prompt_template
    from harbor.agents.installed.kimi_code import KimiCode
    from harbor.agents.options import InstalledAgentOptions
    from harbor.environments.base import BaseEnvironment
    from harbor.models.agent.context import AgentContext
except ModuleNotFoundError as exc:
    if exc.name != "harbor":
        raise
else:
    class TestPrismKimiCodeOptions(InstalledAgentOptions):
        api_key: str | None = None
        base_url: str | None = None
        reasoning_level: str | None = None
        max_context_size: int = _MAX_CONTEXT_SIZE
        system_prompt_path: str = "/opt/testprism/system-prompt.md"
        system_prompt_mode: Literal["replace", "append"] = "replace"
        output_format: Literal["text", "stream-json"] = "text"


    class TestPrismKimiCodeAgent(KimiCode):
        options_model = TestPrismKimiCodeOptions

        @staticmethod
        def name() -> str:
            return "testprism-kimi-code"

        def get_version_command(self) -> str:
            return f"{_KIMI} --version"

        async def install(self, environment: BaseEnvironment) -> None:
            await install_npm_agent(
                self, environment, "@moonshot-ai/kimi-code", "kimi", self._version,
                install_prefix=_INSTALL_PREFIX, launcher=_KIMI,
            )
            await self.exec_as_agent(environment, command=self.get_version_command())

        def _runtime_env(self) -> dict[str, str]:
            env = super()._runtime_env()
            env["KIMI_CODE_HOME"] = _CONTAINER_KIMI_CODE_HOME
            env.pop("KIMI_MODEL_NAME", None)
            return env

        @with_prompt_template
        async def run(
            self, instruction: str, environment: BaseEnvironment, context: AgentContext
        ) -> None:
            options = self.options
            assert isinstance(options, TestPrismKimiCodeOptions)
            api_key = (
                (options.api_key or "").strip()
                or os.environ.get("KIMI_API_KEY", "").strip()
                or os.environ.get("KIMI_MODEL_API_KEY", "").strip()
            )
            if not api_key:
                raise ValueError("KIMI_API_KEY must be provided for kimi-code")
            base_url = (
                (options.base_url or "").strip()
                or os.environ.get("KIMI_BASE_URL", "").strip()
                or os.environ.get("KIMI_MODEL_BASE_URL", "").strip()
                or None
            )
            config = build_config_toml(
                self.model_name or "",
                base_url=base_url,
                max_context_size=options.max_context_size,
                reasoning_level=options.reasoning_level,
            )
            config_prefix, separator, config_suffix = config.partition('api_key = "${KIMI_API_KEY}"\n')
            assert separator, "Kimi config is missing the API key placeholder"
            env = self._runtime_env()
            prompt_path = shlex.quote(options.system_prompt_path)
            prefix = shlex.quote(_system_agent_prefix(options.system_prompt_mode))
            await self.exec_as_agent(
                environment,
                command=f"""set -e
prompt_body=$(cat < {prompt_path})
prompt_body=${{prompt_body#"${{prompt_body%%[![:space:]]*}}"}}
prompt_body=${{prompt_body%"${{prompt_body##*[![:space:]]}}"}}
if [ -z "$prompt_body" ]; then
    printf '%s\\n' 'TestPrism system prompt is empty' >&2
    exit 1
fi
umask 077
mkdir -p "$KIMI_CODE_HOME"
printf '%s%s\\n' {prefix} "$prompt_body" > "$KIMI_CODE_HOME/{_SYSTEM_AGENT_FILE}"
""",
                env=env,
            )
            if self.mcp_servers:
                await self._configure_mcp_servers(environment, env)

            flags = []
            if self._resume:
                flags.append("--continue")
            else:
                flags.append(f'--agent-file "$KIMI_CODE_HOME/{_SYSTEM_AGENT_FILE}"')
            if self.skills_dir:
                flags.append(f"--skills-dir {shlex.quote(self.skills_dir)}")
            if options.output_format == "stream-json":
                flags.append("--output-format stream-json")
            extra_flags = "".join(f" {flag}" for flag in flags)

            api_key_toml_var = f"HARBOR_KIMI_CODE_API_KEY_TOML_{uuid.uuid4().hex.upper()}"
            instruction_var = f"HARBOR_KIMI_CODE_INSTRUCTION_{uuid.uuid4().hex.upper()}"
            # Native TestPrism reads its instruction with shell command substitution.
            run_env = {
                **env,
                "KIMI_API_KEY": api_key,
                api_key_toml_var: _toml_string(api_key),
                instruction_var: instruction.rstrip("\n"),
            }
            await self.exec_as_agent(
                environment,
                command=(
                    "set -o pipefail; "
                    'for name in "${!KIMI_MODEL_@}"; do unset "$name"; done; '
                    'umask 077; mkdir -p "$KIMI_CODE_HOME" || exit $?; '
                    "trap 'rm -f \"$KIMI_CODE_HOME/config.toml\"' EXIT; "
                    f"{{ printf '%s' {shlex.quote(config_prefix)} && "
                    f"printf 'api_key = %s\\n' \"${{{api_key_toml_var}}}\" && "
                    f"printf '%s' {shlex.quote(config_suffix)}; }} "
                    '> "$KIMI_CODE_HOME/config.toml" || exit $?; '
                    f'unset {api_key_toml_var}; '
                    f'prompt_text="${instruction_var}"; unset {instruction_var}; '
                    f'{_KIMI} --model {_MODEL_ALIAS}'
                    f'{extra_flags} -p "$prompt_text" </dev/null 2>&1 | tee /logs/agent/kimi-code.txt'
                ),
                env=run_env,
            )
