"""Per-agent hooks. Job and trial events use Harbor's own JobPlugin API."""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import load_class, settings


@dataclass
class AgentSession:
    """Shared by a single agent's setup, start, and stop hooks.

    The caller's model configuration remains read-only in upstream. Setup
    hooks may change the model and harness parameters. Start hooks can add
    environment variables for the harness process.
    """

    environment: Any
    harness: str
    upstream: Mapping[str, Any]
    model: dict[str, Any]
    harness_params: dict[str, Any]
    logs_dir: Path
    logger: logging.Logger
    env: dict[str, str] = field(default_factory=dict)

    async def put(self, text: str, target: str) -> None:
        """Write ``text`` to the file ``target`` on the VM."""
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "f"
            local.write_text(text, encoding="utf-8")
            await self.environment.upload_file(local, target)


class Plugin:
    """One instance per agent, never shared between concurrent trials."""

    async def on_agent_setup(self, session: AgentSession) -> None:
        """Configure the harness before its files are written."""

    async def on_agent_start(self, session: AgentSession) -> None:
        """Add environment variables for the CLI process."""

    async def on_agent_stop(self, session: AgentSession) -> None:
        """Run in reverse start order, including on timeout or partial startup."""


def load_plugins(configured: list[dict]) -> list[Plugin]:
    plugins = []
    for i, item in enumerate(configured):
        where = f"plugins[{i}]"
        entry = settings(
            where,
            item,
            required=("plugin",),
            optional={"enabled": True, "plugin_params": {}},
        )
        if type(entry["enabled"]) is not bool:
            raise ValueError(f"{where}.enabled must be true or false")
        if not entry["enabled"]:
            continue
        name = entry["plugin"]
        if name == "egress":
            from .egress import EgressPlugin

            cls = EgressPlugin
        else:
            cls = load_class(name)
        if not isinstance(cls, type) or not issubclass(cls, Plugin):
            raise TypeError(f"{where}: {name} must subclass Plugin")
        plugins.append(cls(**entry["plugin_params"]))
    return plugins
