"""The plugin slot: one way to add behaviour to a run without changing this package.

Register this slot via the Harbor 0.27 CLI (not a top-level YAML key):
    --plugin agents_last_exam.runtime.plugins:Plugins --plugin-kwarg 'plugins=[{"plugin":"egress"}]'

Each list entry accepts plugin (built-in or module:Class), enabled (default
true), and plugin_params (keyword arguments for the plugin).

When a hook runs is decided by which hook it is, never by the job config. The
order of the list decides the order among plugins that have the same hook:
hooks that begin something run top to bottom, hooks that end something run
bottom to top, so the first plugin wraps the ones after it.

One set of plugins serves the whole job. With several trials running at once
a plugin is in all of them, so what belongs to one trial goes in the object
the hook is given, not on the plugin.
"""

from __future__ import annotations

import importlib
import json
import logging
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from ..config import load_class, settings

# Plugins that ship with this package: name -> (module in this directory, class).
_BUILT_IN: dict[str, tuple[str, str]] = {"egress": ("egress", "EgressPlugin")}
_active: list[Plugin] = []     # the plugins of the job this process runs


@dataclass
class AgentSession:
    """What a plugin can see and change about one agent run."""

    environment: Any                    # harbor's BaseEnvironment: exec, upload_file, ensure_dirs, ...
    harness: str                        # "codex" or "claude-code"
    upstream: Mapping[str, Any]         # the model as the job config gave it; read-only
    upstream_host: str                  # the host of that model's API
    model: dict[str, Any]               # the model the harness will talk to; a plugin may point it elsewhere
    harness_params: dict[str, Any]      # the harness's own settings; a plugin may change them
    logs_dir: Path                      # this trial's agent directory on this machine
    logger: logging.Logger
    env: dict[str, str] = field(default_factory=dict)   # extra environment variables for the harness command

    async def put(self, text: str, target: str) -> None:
        """Write ``text`` to the file ``target`` on the VM."""
        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "f"
            local.write_text(text, encoding="utf-8")
            await self.environment.upload_file(local, target)


@dataclass
class TrialEnd:
    """A trial that has ended: scored or failed, its files pulled back, its VM deleted."""

    trial_name: str
    task_name: str
    trial_dir: Path                     # on this machine: result.json, agent/, verifier/, artifacts/
    job_dir: Path                       # the job's directory, which holds every trial of the job
    result: dict[str, Any]              # the trial's result.json
    logger: logging.Logger


class Plugin:
    """Base class. Each hook does nothing unless a plugin overrides it."""

    def __init__(self, **params: Any) -> None:
        if params:
            raise ValueError(f"{type(self).__name__} takes no plugin_params, got {', '.join(sorted(params))}")

    async def on_agent_setup(self, session: AgentSession) -> None:
        """Before the harness is configured on the VM. For putting files in
        place, and for changing ``session.model`` and ``session.harness_params``,
        which the harness's config files are then written from. The time spent
        here is not the agent's."""

    async def on_agent_start(self, session: AgentSession) -> None:
        """Right before the harness starts. May add to ``session.env``, which
        the harness command gets."""

    async def on_agent_stop(self, session: AgentSession) -> None:
        """After the harness ended, however it ended: normally, with an error,
        on a timeout. Called for every plugin whose start was attempted. The
        task has not been scored yet."""

    async def on_trial_end(self, trial: TrialEnd) -> None:
        """After the trial ended, whatever became of it, and whoever the agent
        was: the VM is gone and everything the trial left is in ``trial.trial_dir``."""

class Plugins:
    """The slot: the one harbor job plugin a job config names for this package.
    It holds the job's plugins, hands them to the agent for the agent hooks,
    and passes harbor's trial-end event on to them."""

    def __init__(self, *, plugins: Any = None) -> None:
        self.plugins = load_plugins(plugins, where="plugins[].kwargs.plugins")
        self.logger = logging.getLogger(__name__)

    async def on_job_start(self, job: Any) -> None:
        global _active
        _active = self.plugins
        job.on_trial_ended(self._trial_ended)

    async def on_job_end(self, job_result: Any) -> None:
        pass

    async def _trial_ended(self, event: Any) -> None:
        job_dir = Path(event.config.trials_dir)
        trial_dir = job_dir / event.config.trial_name
        trial = TrialEnd(trial_name=event.config.trial_name, task_name=event.task_name, trial_dir=trial_dir, job_dir=job_dir,
                         result=json.loads((trial_dir / "result.json").read_text(encoding="utf-8")), logger=self.logger)
        first: Exception | None = None
        for plugin in reversed(self.plugins):
            try:
                await plugin.on_trial_end(trial)
            except Exception as exc:  # noqa: BLE001 - the others still get the trial
                self.logger.error("plugin %s failed at the end of %s: %s", type(plugin).__name__, trial.trial_name, exc)
                first = first or exc
        if first is not None:
            raise first


def active_plugins() -> list[Plugin]:
    """The plugins of the running job, in the order the job config lists them;
    none when the job config has no slot."""
    return _active


def load_plugins(configured: Any, *, where: str = "plugins") -> list[Plugin]:
    """The enabled plugins of a ``plugins`` list, in order."""
    if configured is None:
        return []
    if not isinstance(configured, list):
        raise ValueError(f"{where} must be a list, got {type(configured).__name__}")
    plugins = []
    for index, item in enumerate(configured):
        entry = settings(f"{where}[{index}]", item, required=("plugin",), optional={"enabled": True, "plugin_params": {}})
        if type(entry["enabled"]) is not bool:
            raise ValueError(f"{where}[{index}].enabled must be true or false")
        if not isinstance(entry["plugin_params"], dict):
            raise ValueError(f"{where}[{index}].plugin_params must be a mapping")
        loaded = _load(str(entry["plugin"]), f"{where}[{index}].plugin")       # a disabled entry is still checked
        if entry["enabled"]:
            plugins.append(loaded(**entry["plugin_params"]))
    return plugins


def _load(name: str, where: str) -> type[Plugin]:
    if ":" in name:
        loaded = load_class(name)
    elif name in _BUILT_IN:
        module, class_name = _BUILT_IN[name]
        loaded = getattr(importlib.import_module(f"{__package__}.{module}"), class_name)
    else:
        raise ValueError(f"{where}: no plugin named {name!r} (built in: {', '.join(_BUILT_IN)}); "
                         "a class is '<module>:<Class>' or '<file.py>:<Class>'")
    if not (isinstance(loaded, type) and issubclass(loaded, Plugin)):
        raise ValueError(f"{where}: {name} is not a subclass of agents_last_exam.runtime.plugins.Plugin")
    return loaded
