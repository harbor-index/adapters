import asyncio
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from testprism.node_agent import (
    DEFAULT_NODE_DIST_URL,
    build_glibc_install_script,
    build_musl_install_script,
    build_node_wrapper_script,
    normalize_npm_version,
    normalize_node_dist_url,
)

CODEX = ("@openai/codex", "codex", "0.172.0")
CODEX_PATHS = {"install_prefix": "/opt/testprism-codex", "launcher": "/usr/local/bin/codex"}


@pytest.mark.parametrize(("version", "expected"), [
    (None, "latest"),
    ("", "latest"),
    (" \t ", "latest"),
    ("0.172.0", "0.172.0"),
    ("@0.172.0", "0.172.0"),
    (" 0.172.0-beta.1 ", "0.172.0-beta.1"),
])
def test_normalize_codex_version(version, expected):
    assert normalize_npm_version(version) == expected


@pytest.mark.parametrize("version", [
    "0.172.0; id", "../x", "-v", "a b", "@", "@@latest", "'latest'", "$TAG", "`id`",
])
def test_invalid_codex_version(version):
    with pytest.raises(ValueError, match="npm version or tag"):
        normalize_npm_version(version)


@pytest.mark.parametrize("url", [None, "", " \t "])
def test_default_node_dist_url(url):
    assert normalize_node_dist_url(url) == DEFAULT_NODE_DIST_URL


def test_normalize_node_dist_url():
    assert normalize_node_dist_url(" http://example.org/node/// ") == "http://example.org/node"


@pytest.mark.parametrize("url", [
    "ftp://example.org", "https:///dist", "https://example.org/a b",
    "https://exam\nple.org/dist", "https://example.org/\x7f",
])
def test_invalid_node_dist_url(url):
    with pytest.raises(ValueError, match="Node distribution URL"):
        normalize_node_dist_url(url)


def test_codex_wrapper():
    script = build_node_wrapper_script("/opt/runtime space/bin/node", "/opt/runtime/bin/codex")
    assert script == '#!/bin/sh\nexec \'/opt/runtime space/bin/node\' /opt/runtime/bin/codex "$@"\n'
    assert "PATH=" not in script


def test_glibc_install_script():
    script = build_glibc_install_script(*CODEX, **CODEX_PATHS)
    subprocess.run(["sh", "-n"], input=script, text=True, check=True)
    for forbidden in ("nvm", "NVM_DIR", ".bashrc", "--retry-all-errors", "/usr/local/bin/node",
                      "/usr/local/bin/npm", "set -o pipefail"):
        assert forbidden not in script
    for required in ("SHASUMS256.txt", "sha256sum -c", "/opt/testprism-codex", "/usr/local/bin/codex",
                     "chmod -R a+rX", "latest-v22.x", "@openai/codex@0.172.0", "fetch_with_retry",
                     "--fetch-retries=5", 'exec /opt/testprism-codex/node/bin/node'):
        assert required in script


def test_musl_install_script():
    script = build_musl_install_script(*CODEX, **CODEX_PATHS)
    subprocess.run(["sh", "-n"], input=script, text=True, check=True)
    assert "@openai/codex@0.172.0" in script
    assert 'npm_config_prefix="$INSTALL_PREFIX/node"' in script
    assert 'exec node /opt/testprism-codex/node/bin/codex "$@"' in script
    assert "PATH=" not in script
    assert "--fetch-retries=5" in script


@pytest.fixture
def agent(tmp_path):
    pytest.importorskip("harbor")
    from harbor.agents.factory import AgentFactory
    from harbor.models.trial.config import AgentConfig

    return AgentFactory.create_agent_from_config(
        AgentConfig(
            import_path="testprism.codex_agent:TestPrismCodexAgent",
            model_name="gpt-6.2-sol",
            kwargs={
                "version": "0.172.0",
                "reasoning_effort": "xhigh",
                "config": {"model_instructions_file": "/opt/testprism/system-prompt.md"},
            },
        ),
        logs_dir=tmp_path,
    )


def test_harbor_factory_and_inheritance(agent):
    from harbor.agents.installed.codex import Codex

    from testprism.codex_agent import TestPrismCodexAgent

    assert type(agent) is TestPrismCodexAgent
    assert agent.name() == "testprism-codex"
    assert agent._version == "0.172.0"
    assert agent.build_cli_flags() == "-c model_reasoning_effort=xhigh"
    assert TestPrismCodexAgent.run is Codex.run
    assert TestPrismCodexAgent.convert_trajectory is Codex.convert_trajectory
    assert TestPrismCodexAgent.populate_context_post_run is Codex.populate_context_post_run
    assert TestPrismCodexAgent.options_model is Codex.options_model
    assert TestPrismCodexAgent.acp_command is Codex.acp_command


def test_install_skips_matching_codex(agent, monkeypatch):
    from harbor.environments.base import ExecResult

    dependencies = AsyncMock()
    monkeypatch.setattr(agent, "ensure_system_dependencies", dependencies)
    environment = SimpleNamespace(exec=AsyncMock(
        return_value=ExecResult(return_code=0, stdout="codex-cli 0.172.0\n"),
    ))
    asyncio.run(agent.install(environment))
    environment.exec.assert_awaited_once()
    assert "codex --version" in environment.exec.await_args.kwargs["command"]
    dependencies.assert_not_awaited()


@pytest.mark.parametrize("musl", [False, True])
def test_install_for_container_libc(agent, monkeypatch, musl):
    from harbor.environments.base import ExecResult

    monkeypatch.setenv("TESTPRISM_NODE_DIST_URL", " https://example.org/node/ ")
    monkeypatch.setenv("NVM_NODEJS_ORG_MIRROR", "https://example.org/fallback")
    dependencies = AsyncMock()
    monkeypatch.setattr(agent, "ensure_system_dependencies", dependencies)
    environment = SimpleNamespace(exec=AsyncMock(side_effect=[
        ExecResult(return_code=127),
        ExecResult(return_code=0 if musl else 1),
        ExecResult(return_code=0),
        ExecResult(return_code=0, stdout="codex-cli 0.172.0\n"),
    ]))
    asyncio.run(agent.install(environment))

    version, detect, install, verify = [call.kwargs for call in environment.exec.await_args_list]
    assert "codex --version" in version["command"]
    assert detect == {
        "command": "ldd --version 2>&1 | grep -qi musl || [ -f /etc/alpine-release ]",
        "user": "root",
    }
    if musl:
        dependencies.assert_awaited_once_with(environment, ("curl", "bash", "nodejs", "npm"))
        expected_script = build_musl_install_script(*CODEX, **CODEX_PATHS)
    else:
        dependencies.assert_awaited_once_with(environment, ("curl", "bash"))
        expected_script = build_glibc_install_script(
            *CODEX, **CODEX_PATHS, node_dist_url="https://example.org/node",
        )
    assert install["user"] == "root"
    assert install["command"].removeprefix("set -o pipefail; ") == expected_script
    assert verify.get("user") is None
    assert verify["command"].removeprefix("set -o pipefail; ") == "codex --version"
