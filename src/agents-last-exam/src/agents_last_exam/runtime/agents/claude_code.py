"""The claude-code harness: the Claude Code CLI already in the ALE image.

Its ``base_url`` must serve the Anthropic Messages API.
"""

from __future__ import annotations

import json

from .image import AGENT_LOGS, CUA_MCP, CUA_URL, NODE, WORK, cli_argument

NAME = "claude-code"
PROVIDER = "anthropic"
DEFAULT_BASE_URL = "https://api.anthropic.com"
PARAMS: dict = {}  # this harness has no settings of its own
HOME = r"C:\harbor\claude-home"
SESSIONS = (HOME + r"\projects", AGENT_LOGS + r"\sessions\projects")
_CLI = r"C:\Users\User\.local\claude.cmd"
# The CLI disables these interactive or orchestration tools in ALE runs as well.
_DISALLOWED = (
    "EnterPlanMode",
    "ExitPlanMode",
    "EnterWorktree",
    "ExitWorktree",
    "AskUserQuestion",
    "TaskOutput",
    "TaskStop",
    "RemoteTrigger",
)


def files(model: dict, params: dict) -> dict[str, str]:
    """Config files to put on the VM before the run: {path: text}."""
    mcp = {
        "mcpServers": {
            "cua": {
                "command": NODE,
                "args": [CUA_MCP],
                "env": {"CUA_SERVER_URL": CUA_URL},
            }
        }
    }
    return {WORK + r"\mcp_config.json": json.dumps(mcp, indent=2)}


def command(model: dict, params: dict) -> tuple[str, dict[str, str]]:
    """The CLI invocation for one unattended run, and its environment."""
    # `-p` with no prompt argument reads stdin; a literal "-" would become prompt text.
    argv = [
        f'"{_CLI}"',
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--mcp-config",
        f'"{WORK}\\mcp_config.json"',
        "--model",
        cli_argument(model["name"]),
    ]
    if model["effort"]:
        argv += ["--effort", cli_argument(model["effort"])]
    argv += ["--dangerously-skip-permissions"]
    for tool in _DISALLOWED:
        argv += ["--disallowedTools", tool]
    env = {
        "CLAUDE_CONFIG_DIR": HOME,
        "ANTHROPIC_AUTH_TOKEN": model["api_key"],
        "ANTHROPIC_API_KEY": "",
        "ANTHROPIC_BASE_URL": model["base_url"] or DEFAULT_BASE_URL,
        "DISABLE_AUTOUPDATER": "1",
    }
    return " ".join(argv), env


def populate_context(logs_dir, model: dict, context, logger) -> None:
    """Token and cost totals and the ATIF trajectory, from the CLI's session files."""
    from harbor.agents.installed.claude_code import ClaudeCode

    ClaudeCode(logs_dir=logs_dir, model_name=model["name"]).populate_context_post_run(
        context
    )
