import asyncio
import os
import shlex
import subprocess
import tomllib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from testprism.kimi_code_agent import (
    build_config_toml,
    normalize_model_name,
    render_system_agent_markdown,
)

SYSTEM_PROMPT = Path(__file__).resolve().parents[1] / (
    "src/testprism/task-template/environment/system-prompt.md"
)
HEADER = (
    "---\n"
    "name: testprism-system\n"
    "description: TestPrism system prompt bridge for Kimi Code\n"
    "---\n\n"
)


@pytest.mark.parametrize("model", ["kimi-k3.1-pro", "kimi/kimi-k3.1-pro", "  kimi/kimi-k3.1-pro  "])
def test_normalize_model_name(model):
    assert normalize_model_name(model) == "kimi-k3.1-pro"


@pytest.mark.parametrize("model", [None, "", " \t ", "provider/ "])
def test_normalize_model_name_requires_model(model):
    with pytest.raises(ValueError, match="model_name"):
        normalize_model_name(model)


def test_default_config():
    config = tomllib.loads(build_config_toml("kimi/kimi-k3.1-pro"))
    assert config == {
        "default_model": "testprism/default",
        "default_permission_mode": "auto",
        "telemetry": False,
        "providers": {"testprism": {"type": "kimi", "api_key": "${KIMI_API_KEY}"}},
        "models": {"testprism/default": {
            "provider": "testprism",
            "model": "kimi-k3.1-pro",
            "max_context_size": 262144,
            "capabilities": ["thinking", "tool_use"],
        }},
    }
    assert "thinking" not in tomllib.loads(build_config_toml("model", reasoning_level=" \t "))


def test_config_quotes_optional_values():
    url = 'https://example.com/v1?q="path\\🐈"'
    config = tomllib.loads(build_config_toml(
        "model", base_url=url, max_context_size=8192, reasoning_level=" medium ",
    ))
    assert config["providers"]["testprism"]["base_url"] == url
    assert config["thinking"] == {"enabled": True, "effort": "medium"}
    assert config["models"]["testprism/default"]["max_context_size"] == 8192


def test_system_agent_modes():
    prompt = " \t\nOne line\n\nTwo lines  \n"
    assert render_system_agent_markdown(prompt) == HEADER + "One line\n\nTwo lines\n"
    assert render_system_agent_markdown(prompt, "append") == (
        HEADER + "${base_prompt}\n\nOne line\n\nTwo lines\n"
    )


def test_system_agent_rejects_invalid_mode():
    with pytest.raises(ValueError, match="mode"):
        render_system_agent_markdown("A prompt", "prepend")


@pytest.mark.parametrize("mode", ["replace", "append"])
def test_system_agent_rejects_empty_prompt(mode):
    with pytest.raises(ValueError, match="empty"):
        render_system_agent_markdown(" \n\t", mode)


@pytest.fixture
def make_agent(tmp_path, monkeypatch):
    pytest.importorskip("harbor")
    from harbor.agents.factory import AgentFactory
    from harbor.models.trial.config import AgentConfig

    for name in ("KIMI_API_KEY", "KIMI_MODEL_API_KEY", "KIMI_BASE_URL", "KIMI_MODEL_BASE_URL"):
        monkeypatch.delenv(name, raising=False)

    def create(**agent_kwargs):
        return AgentFactory.create_agent_from_config(
            AgentConfig(
                import_path="testprism.kimi_code_agent:TestPrismKimiCodeAgent",
                model_name="kimi/kimi-k3.1-pro",
                kwargs={"version": "0.36.1", "reasoning_level": "medium", **agent_kwargs},
            ),
            logs_dir=tmp_path,
        )

    return create


@pytest.mark.parametrize("exit_code", [0, 42])
def test_harbor_factory_and_run(make_agent, tmp_path, monkeypatch, exit_code):
    from harbor.environments.base import ExecResult
    from harbor.models.agent.context import AgentContext

    agent = make_agent()
    assert agent.name() == "testprism-kimi-code"
    assert agent._version == "0.36.1"
    assert agent.parse_version("0.36.1\n") == "0.36.1"
    api_key = 'sk-test-"quote"\\$dollar'
    monkeypatch.setenv("KIMI_API_KEY", api_key)
    monkeypatch.setenv("KIMI_MODEL_API_KEY", "fixture-legacy-key")
    monkeypatch.setenv("KIMI_BASE_URL", "https://example.com/v1")
    monkeypatch.setenv("KIMI_MODEL_BASE_URL", "https://legacy.example.com")
    environment = SimpleNamespace(exec=AsyncMock(return_value=ExecResult(return_code=0)))

    instruction = 'Preserve $vars, "quotes" and $(commands)\nsecond line\n'
    asyncio.run(agent.run(instruction, environment, AgentContext()))
    setup, run = [call.kwargs for call in environment.exec.await_args_list]

    assert "/opt/testprism/system-prompt.md" in setup["command"]
    assert "config.toml" not in setup["command"]
    assert "testprism-system-agent.md" in setup["command"]
    assert setup["env"]["KIMI_CODE_HOME"] == run["env"]["KIMI_CODE_HOME"] == "/tmp/testprism-kimi-home"
    assert all("API_KEY" not in key for key in setup["env"])
    assert all(api_key not in value for value in setup["env"].values())
    assert all(api_key not in call["command"] for call in (setup, run))

    # Run the actual setup payload in POSIX sh with the staged prompt fixture.
    command = setup["command"].removeprefix("set -o pipefail; ")
    command = command.replace("/opt/testprism/system-prompt.md", shlex.quote(str(SYSTEM_PROMPT)))
    home = tmp_path / "kimi-home"
    subprocess.run(["sh", "-c", command], env={"KIMI_CODE_HOME": str(home)}, check=True)
    assert (home / "testprism-system-agent.md").read_text() == render_system_agent_markdown(
        SYSTEM_PROMPT.read_text(),
    )
    config_path = home / "config.toml"
    assert not config_path.exists()

    run_env = run["env"]
    assert run_env["KIMI_API_KEY"] == api_key
    for key in ("KIMI_DISABLE_TELEMETRY", "KIMI_CODE_NO_AUTO_UPDATE", "NO_COLOR"):
        assert run_env[key] == "true"
    assert all(not key.startswith("KIMI_MODEL_") for key in run_env)
    key_var, = [key for key in run_env if key.startswith("HARBOR_KIMI_CODE_API_KEY_TOML_")]
    prompt_var, = [key for key in run_env if key.startswith("HARBOR_KIMI_CODE_INSTRUCTION_")]
    assert run_env[prompt_var] == instruction.rstrip("\n")
    assert instruction.strip() not in run["command"]
    assert 'for name in "${!KIMI_MODEL_@}"; do unset "$name"; done' in run["command"]
    assert f'prompt_text="${prompt_var}"; unset {prompt_var};' in run["command"]
    assert run["command"].startswith("set -o pipefail;")
    assert "PATH=" not in run["command"] and "nvm.sh" not in run["command"]
    assert (
        '/opt/testprism-kimi/kimi --model testprism/default --agent-file "$KIMI_CODE_HOME/testprism-system-agent.md"'
        ' -p "$prompt_text" </dev/null 2>&1 | tee /logs/agent/kimi-code.txt'
    ) in run["command"]

    # A local Kimi stub captures the config before the run shell removes it.
    captured_config = tmp_path / "captured-config.toml"
    stub = tmp_path / "kimi"
    stub.write_text(
        "#!/bin/sh\n"
        f'test "$KIMI_API_KEY" = {shlex.quote(api_key)} || exit 11\n'
        "if env | grep -q '^KIMI_MODEL_'; then exit 12; fi\n"
        f'test -z "${{{prompt_var}+x}}${{{key_var}+x}}" || exit 13\n'
        f'cp "$KIMI_CODE_HOME/config.toml" {shlex.quote(str(captured_config))} || exit 14\n'
        "printf '%s\\000' \"$@\"\n"
        f"exit {exit_code}\n"
    )
    stub.chmod(0o700)
    log = tmp_path / "kimi.log"
    command = run["command"].replace("/opt/testprism-kimi/kimi", shlex.quote(str(stub)))
    command = command.replace("/logs/agent/kimi-code.txt", shlex.quote(str(log)))
    result = subprocess.run(["bash", "-c", command], env={
        **run_env, "HOME": str(tmp_path), "PATH": f"{tmp_path}{os.pathsep}{os.defpath}",
        "KIMI_CODE_HOME": str(home), "KIMI_MODEL_NAME": "conflict",
        "KIMI_MODEL_OTHER_OVERRIDE": "conflict",
    }, capture_output=True)
    assert result.returncode == exit_code, result.stderr
    assert not config_path.exists()
    config = tomllib.loads(captured_config.read_text())
    assert config["providers"]["testprism"] == {
        "type": "kimi", "api_key": api_key, "base_url": "https://example.com/v1",
    }
    assert config["models"]["testprism/default"] == {
        "provider": "testprism", "model": "kimi-k3.1-pro", "max_context_size": 262144,
        "capabilities": ["thinking", "tool_use"],
    }
    assert config["thinking"] == {"enabled": True, "effort": "medium"}
    assert log.read_bytes().decode().split("\0")[:-1] == [
        "--model", "testprism/default", "--agent-file",
        str(home / "testprism-system-agent.md"), "-p", instruction.rstrip("\n"),
    ]


@pytest.mark.parametrize("contents", [None, " \n\t\n"])
def test_missing_or_blank_container_prompt_stops_run(make_agent, tmp_path, contents):
    from harbor.agents.installed.base import NonZeroAgentExitCodeError
    from harbor.environments.base import ExecResult
    from harbor.models.agent.context import AgentContext

    prompt_path = tmp_path / "custom prompt.md"
    if contents is not None:
        prompt_path.write_text(contents)
    agent = make_agent(api_key="fixture-key", system_prompt_path=str(prompt_path))
    home = tmp_path / "kimi-home"

    async def local_exec(command, env, **kwargs):
        result = subprocess.run(
            ["sh", "-c", command.removeprefix("set -o pipefail; ")],
            env={**env, "KIMI_CODE_HOME": str(home)},
            capture_output=True, text=True,
        )
        return ExecResult(return_code=result.returncode, stdout=result.stdout, stderr=result.stderr)

    environment = SimpleNamespace(exec=AsyncMock(side_effect=local_exec))
    with pytest.raises(NonZeroAgentExitCodeError):
        asyncio.run(agent.run("Instruction", environment, AgentContext()))
    assert environment.exec.await_count == 1
    assert not (home / "testprism-system-agent.md").exists()


def test_explicit_options_legacy_fallback_and_resume(make_agent, tmp_path, monkeypatch):
    from harbor.environments.base import ExecResult
    from harbor.models.agent.context import AgentContext
    from harbor.models.task.config import MCPServerConfig

    monkeypatch.setenv("KIMI_MODEL_API_KEY", "fixture-legacy-key")
    monkeypatch.setenv("KIMI_MODEL_BASE_URL", "https://legacy.example.com/v1")
    environment = SimpleNamespace(exec=AsyncMock(return_value=ExecResult(return_code=0)))
    agent = make_agent(
        api_key=" fixture-option-key ", system_prompt_mode="append", output_format="stream-json",
        system_prompt_path=str(SYSTEM_PROMPT),
    )
    agent.skills_dir = "/skills/with spaces"
    agent.mcp_servers = [MCPServerConfig(name="sample", transport="stdio", command="sample-tool")]

    asyncio.run(agent.resume("Instruction", environment, AgentContext()))
    setup, mcp, run = [call.kwargs for call in environment.exec.await_args_list]
    home = tmp_path / "kimi-home"
    subprocess.run(
        ["sh", "-c", setup["command"].removeprefix("set -o pipefail; ")],
        env={"KIMI_CODE_HOME": str(home)}, check=True,
    )
    assert (home / "testprism-system-agent.md").read_text() == render_system_agent_markdown(
        SYSTEM_PROMPT.read_text(), "append",
    )
    assert "https://legacy.example.com/v1" in run["command"]
    assert "mcp.json" in mcp["command"] and "sample-tool" in mcp["command"]
    assert mcp["env"]["KIMI_CODE_HOME"] == "/tmp/testprism-kimi-home"
    for call in (setup, mcp):
        assert all("API_KEY" not in key for key in call["env"])
        assert "fixture-option-key" not in call["env"].values()
        assert "fixture-legacy-key" not in call["env"].values()
    for call in (setup, mcp, run):
        assert "fixture-option-key" not in call["command"]
        assert "fixture-legacy-key" not in call["command"]
    assert run["env"]["KIMI_API_KEY"] == "fixture-option-key"
    assert "--agent-file" not in run["command"]
    assert "--continue --skills-dir '/skills/with spaces' --output-format stream-json -p" in run["command"]

    environment.exec.reset_mock()
    asyncio.run(make_agent(base_url="https://option.example.com").run(
        "Instruction", environment, AgentContext(),
    ))
    setup, run = [call.kwargs for call in environment.exec.await_args_list]
    assert "https://option.example.com" in run["command"]
    assert run["env"]["KIMI_API_KEY"] == "fixture-legacy-key"


def test_harbor_requires_key(make_agent):
    from harbor.models.agent.context import AgentContext

    environment = SimpleNamespace(exec=AsyncMock())
    with pytest.raises(ValueError, match="KIMI_API_KEY"):
        asyncio.run(make_agent().run("Instruction", environment, AgentContext()))
    environment.exec.assert_not_awaited()


@pytest.mark.parametrize("musl", [False, True])
def test_install_uses_private_kimi_launcher(make_agent, monkeypatch, musl):
    from harbor.environments.base import ExecResult

    agent = make_agent()
    dependencies = AsyncMock()
    monkeypatch.setattr(agent, "ensure_system_dependencies", dependencies)
    environment = SimpleNamespace(exec=AsyncMock(side_effect=[
        ExecResult(return_code=0 if musl else 1),
        ExecResult(return_code=0),
        ExecResult(return_code=0, stdout="0.36.1\n"),
    ]))
    asyncio.run(agent.install(environment))

    _, install, version = [call.kwargs for call in environment.exec.await_args_list]
    dependencies.assert_awaited_once_with(
        environment, ("curl", "bash", "nodejs", "npm") if musl else ("curl", "bash"),
    )
    assert install["user"] == "root"
    script = install["command"].removeprefix("set -o pipefail; ")
    subprocess.run(["sh", "-n"], input=script, text=True, check=True)
    assert "@moonshot-ai/kimi-code@0.36.1" in script
    assert "LAUNCHER=/opt/testprism-kimi/kimi\n" in script
    assert "nvm" not in script and ".bashrc" not in script and "export PATH=" not in script
    node = "node" if musl else "/opt/testprism-kimi/node/bin/node"
    assert f'exec {node} /opt/testprism-kimi/node/bin/kimi "$@"' in script
    assert agent.get_version_command() == "/opt/testprism-kimi/kimi --version"
    assert version["command"].removeprefix("set -o pipefail; ") == agent.get_version_command()
