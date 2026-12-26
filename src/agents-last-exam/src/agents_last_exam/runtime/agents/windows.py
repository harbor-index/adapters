"""The harbor agent: run a model through a harness CLI inside the task's Windows VM.

    agents:
      - import_path: agents_last_exam.runtime.agents:WindowsAgent
        kwargs: {harness: ..., model: {...}}

``harness`` names the CLI that drives the VM and ``harness_params`` is what
that harness needs; ``model`` says which model it talks to. The job's plugins
(``plugins/base.py``) get their agent hooks from here.

Both CLIs are already in the ALE image, as is the ``cua-desktop`` MCP bridge
(screenshot, mouse, keyboard over the VM's cua-server). The CLI is launched the
way ALE's own deployers launch it: prompt on stdin, JSON events to
``transcript.jsonl``, unattended (no permission prompts, no sandbox).
Everything lands in ``C:/logs/agent``, which harbor copies back; the CLI's
session files are copied there too so harbor's own converters write the ATIF
``trajectory.json`` and token/cost totals.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.result import AgentInfo
from harbor.utils.env import resolve_env_vars

from ..config import reject_placeholders, reject_unknown, settings
from ..plugins import AgentSession, Plugin, active_plugins
from . import claude_code, codex
from .image import AGENT_LOGS, WORK

HARNESSES = {module.NAME: module for module in (claude_code, codex)}
# What harbor itself passes to an agent besides BaseAgent's own parameters.
_FROM_HARBOR = ("extra_env", "override_setup_timeout_sec")
RECEIPT = "harness-exit.json"


class WindowsAgent(BaseAgent):
    capabilities = AgentCapabilities(windows=True, atif=True)

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        *args,
        harness: str | None = None,
        harness_params: dict | None = None,
        model: dict | None = None,
        **kwargs,
    ):
        reject_unknown(
            "agents[].kwargs",
            kwargs,
            (*inspect.signature(BaseAgent.__init__).parameters, *_FROM_HARBOR),
        )
        if harness not in HARNESSES:
            raise ValueError(
                f"harness must be one of {', '.join(HARNESSES)}, got {harness!r}"
            )
        self._harness = HARNESSES[harness]
        self._params = settings(
            "harness_params", harness_params, optional=self._harness.PARAMS
        )
        chosen = settings(
            "model",
            model,
            required=("api_key",),
            optional={"name": None, "base_url": None, "effort": None},
        )
        # A Harbor model override (-m) takes precedence over the job's default.
        if model_name is not None:
            chosen["name"] = model_name
        if not chosen["name"]:
            raise ValueError("Set the model with -m or kwargs.model.name")
        reject_placeholders(**{f"model.{key}": value for key, value in chosen.items()})
        # api_key is normally "${VAR}", read from the environment of the machine running harbor.
        if not isinstance(chosen["api_key"], str):
            raise TypeError("model.api_key must be a string")
        chosen["api_key"] = resolve_env_vars({"api_key": chosen["api_key"]})["api_key"]
        if not chosen["api_key"].strip():
            raise ValueError("model.api_key resolved to an empty value")
        self._model = chosen
        self._plugins = active_plugins()
        self._session: AgentSession | None = None
        super().__init__(logs_dir, chosen["name"], *args, **kwargs)

    @staticmethod
    def name() -> str:
        return "ale-windows"

    def version(self) -> str | None:
        return self._harness.NAME

    def to_agent_info(self) -> AgentInfo:
        # One entry per harness in job stats, also when both run the same model.
        info = super().to_agent_info()
        info.name = f"ale-{self._harness.NAME}"
        return info

    def _record(self, **receipt) -> None:
        """What became of the harness command, for whoever reads the trial:
        ``not_started``, ``running``, ``exited`` with its ``return_code``,
        ``interrupted`` (cancelled, e.g. by the agent timeout) or ``execution_error``."""
        path = self.logs_dir / RECEIPT
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix(".pending")
        pending.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        pending.replace(path)

    async def setup(self, environment: BaseEnvironment) -> None:
        self._record(status="not_started", return_code=None)
        host = (
            urllib.parse.urlsplit(
                self._model["base_url"] or self._harness.DEFAULT_BASE_URL
            ).hostname
            or ""
        )
        session = self._session = AgentSession(
            environment=environment,
            harness=self._harness.NAME,
            upstream=MappingProxyType(self._model),
            upstream_host=host,
            model=dict(self._model),
            harness_params=copy.deepcopy(self._params),
            logs_dir=self.logs_dir,
            logger=self.logger,
        )
        for plugin in self._plugins:  # they may point the harness somewhere else first
            await plugin.on_agent_setup(session)
        endpoint = urllib.parse.urlsplit(
            session.model["base_url"] or self._harness.DEFAULT_BASE_URL
        )
        if (
            endpoint.scheme != "https"
            or not endpoint.hostname
            or endpoint.username is not None
        ):
            raise ValueError(
                "Model endpoints require HTTPS without embedded credentials"
            )
        for target, text in self._harness.files(
            session.model, session.harness_params
        ).items():
            await session.put(text, target)
        await environment.ensure_dirs([AGENT_LOGS, self._harness.HOME])

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        from harbor.agents.installed.base import NonZeroAgentExitCodeError

        session = self._session
        if session is None:
            raise RuntimeError("The agent has not been set up")
        await session.put(instruction, f"{WORK}\\prompt.txt")
        started: list[Plugin] = []
        failure: BaseException | None = None
        result = None
        try:
            for plugin in self._plugins:
                started.append(plugin)  # a start that fails half way is still stopped
                await plugin.on_agent_start(session)
            result = await self._run_harness(environment, session)
        except BaseException as exc:
            failure = exc
            raise
        finally:
            # Also after a timeout: plugins undo what they did, then the CLI's session
            # files (harbor's converter builds trajectory.json from them) and everything
            # the agent wrote in its working directory go next to the transcript.
            stop_error = await asyncio.shield(
                self._finish(environment, session, started)
            )
            if stop_error is not None and failure is None:
                raise stop_error
        if result.return_code != 0:
            raise NonZeroAgentExitCodeError(
                f"{self._harness.NAME} exited {result.return_code}; see agent/stderr.log and agent/transcript.jsonl"
            )

    async def _run_harness(self, environment: BaseEnvironment, session: AgentSession):
        argv, env = self._harness.command(session.model, session.harness_params)
        command = f'{argv} < "{WORK}\\prompt.txt" > "{AGENT_LOGS}\\transcript.jsonl" 2> "{AGENT_LOGS}\\stderr.log"'
        receipt = {
            "status": "running",
            "return_code": None,
            "started_at": datetime.now(UTC).isoformat(),
        }
        self._record(**receipt)
        try:
            result = await environment.exec(
                command, cwd=WORK, env={**env, **session.env}
            )
            receipt.update(status="exited", return_code=result.return_code)
            return result
        except asyncio.CancelledError:
            receipt.update(status="interrupted")
            raise
        except Exception as exc:
            receipt.update(status="execution_error", error_type=type(exc).__name__)
            raise
        finally:
            receipt["finished_at"] = datetime.now(UTC).isoformat()
            self._record(**receipt)

    async def _finish(
        self, environment: BaseEnvironment, session: AgentSession, started: list[Plugin]
    ) -> Exception | None:
        """Stop the plugins, innermost first, then collect. Returns the first
        error a plugin raised while stopping; every plugin is stopped regardless."""
        first: Exception | None = None
        for plugin in reversed(started):
            try:
                await plugin.on_agent_stop(session)
            except Exception as exc:  # noqa: BLE001 - the others still have to stop
                self.logger.error(
                    "plugin %s failed to stop: %s", type(plugin).__name__, exc
                )
                first = first or exc
        await self._collect(environment)
        return first

    async def _collect(self, environment: BaseEnvironment) -> None:
        copies = (
            ("session files", self._harness.SESSIONS),
            ("working directory", (WORK, f"{AGENT_LOGS}\\work")),
        )
        for what, (source, dest) in copies:
            try:
                r = await environment.exec(
                    f'if exist "{source}\\" xcopy /E /I /Y /Q "{source}" "{dest}" >NUL',
                    timeout_sec=600,
                )
                if r.return_code != 0:
                    self.logger.warning(
                        "copying the %s %s failed (rc=%s): %s",
                        self._harness.NAME,
                        what,
                        r.return_code,
                        r.stderr,
                    )
            except Exception as exc:  # noqa: BLE001 - the transcript is still there
                self.logger.warning(
                    "copying the %s %s failed: %s", self._harness.NAME, what, exc
                )

    def populate_context_post_run(self, context: AgentContext) -> None:
        self._harness.populate_context(self.logs_dir, self._model, context, self.logger)
