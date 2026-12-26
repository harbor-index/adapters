"""Where things are in the ALE Windows image; identical in every cloud's copy of it."""

import re

NODE = r"C:\Users\User\node-v24.12.0-win-x64\node.exe"
CUA_MCP = r"C:\Users\User\cua_mcp_server\src\index.js"
CUA_URL = "http://127.0.0.1:5000"  # the MCP bridge runs in the VM, next to cua-server
WORK = r"C:\harbor\agent-work"
AGENT_LOGS = (
    r"C:\logs\agent"  # harbor's agent_dir on Windows; copied back after the run
)


def cli_argument(value: str) -> str:
    """A model ID or effort crosses both cmd.exe and the .cmd launcher."""
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9_][A-Za-z0-9_./:+@\[\]-]*", value
    ):
        raise ValueError("Invalid CLI model name or effort")
    return f'"{value}"'
