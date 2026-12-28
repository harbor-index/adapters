"""Run a preinstalled ALE CLI with the guest's CUA desktop MCP bridge.

Harbor owns connection settings, credential resolution and trial lifecycle.
The CLI receives the prompt on stdin and writes JSON events under C:/logs/agent.
"""

from __future__ import annotations

import asyncio
import copy
import json
from datetime import UTC, datetime
from types import MappingProxyType

from harbor.agents.agent_auth_resolution import (
    SKIP_MODEL_PARSING_PROVIDER,
    ModelConnectionSpec,
)
from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.options import AgentOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.result import AgentInfo

from ..config import model_endpoint, reject_placeholders, settings
from ..lifecycle import settle
from ..plugins import AgentSession, Plugin, load_plugins
from . import claude_code, codex
from .image import AGENT_LOGS, WORK

HARNESSES = {module.NAME: module for module in (claude_code, codex)}
RECEIPT = "harness-exit.json"
_STOP_TIMEOUT = 90  # Bound third-party cleanup before Harbor releases the VM.


class WindowsOptions(AgentOptions):
    harness: str
    harness_params: dict | None = None
    plugins: list[dict] | None = None


class WindowsAgent(BaseAgent):
    capabilities = AgentCapabilities(
        windows=True, atif=True, base_url=True, reasoning_effort=True
    )
    options_model = WindowsOptions
    MODEL_CONNECTION = ModelConnectionSpec()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        connection = self.model_connection
        self.check_model_credentials(connection, kwargs=kwargs, env=self.extra_env)
        self._harness = HARNESSES[self.options.harness]
        self._params = settings(
            "harness_params", self.options.harness_params, optional=self._harness.PARAMS
        )
        if not self.model_name:
            raise ValueError("Set model_name or pass -m")
        self._api_key = connection.api_key
        self._model = {
            "name": connection.model_id or self.model_name,
            "base_url": connection.user_supplied_base_url
            or self._harness.DEFAULT_BASE_URL,
            "effort": self.options.reasoning_effort,
        }
        reject_placeholders(**self._model)
        self._plugins = load_plugins(self.options.plugins or [])
        self._session: AgentSession | None = None

    @classmethod
    def check_model_credentials(cls, connection, *, kwargs, env, explicit_env=None):
        harness = HARNESSES.get(kwargs.get("harness"))
        if not harness:
            raise ValueError(f"harness must be one of {', '.join(HARNESSES)}")
        if connection.user_supplied_base_url:
            model_endpoint(connection.user_supplied_base_url)
        elif connection.provider not in (
            None,
            SKIP_MODEL_PARSING_PROVIDER,
            harness.PROVIDER,
        ):
            raise ValueError(
                f"Specify an HTTPS base_url for {connection.provider} with {harness.NAME}"
            )
        # Harbor also uses this explicit name to scrub trial output before upload.
        if (
            not kwargs.get("model_api_key_name")
            or not (connection.api_key or "").strip()
        ):
            raise ValueError(
                "Set model_api_key_name to a nonempty runner environment variable"
            )

    @property
    def extra_env(self) -> dict[str, str]:
        # Do not forward a scoped model credential to setup, hooks or log copies.
        env = super().extra_env
        if self._model_api_key_name:
            env.pop(self._model_api_key_name, None)
        return env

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
        session = self._session = AgentSession(
            environment=environment,
            harness=self._harness.NAME,
            upstream=MappingProxyType(self._model),
            model=dict(self._model),
            harness_params=copy.deepcopy(self._params),
            logs_dir=self.logs_dir,
            logger=self.logger,
        )
        for plugin in self._plugins:  # they may point the harness somewhere else first
            await plugin.on_agent_setup(session)
        model_endpoint(session.model["base_url"])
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
        try:
            for plugin in self._plugins:
                started.append(plugin)  # a start that fails half way is still stopped
                await plugin.on_agent_start(session)
            result = await self._run_harness(environment, session)
            if result.return_code != 0:
                raise NonZeroAgentExitCodeError(
                    f"{self._harness.NAME} exited {result.return_code}; see agent/stderr.log and agent/transcript.jsonl"
                )
        except BaseException as exc:
            failure = exc
            raise
        finally:
            # Also after a timeout: plugins undo what they did, then the CLI's session
            # files (harbor's converter builds trajectory.json from them) and everything
            # the agent wrote in its working directory go next to the transcript.
            stop_error = await settle(
                self._finish(environment, session, started),
                propagate_cancel=failure is None,
            )
            if stop_error is not None and failure is None:
                raise stop_error

    async def _run_harness(self, environment: BaseEnvironment, session: AgentSession):
        model_endpoint(session.model["base_url"])
        argv, env = self._harness.command(
            {**session.model, "api_key": self._api_key}, session.harness_params
        )
        command = f'{argv} < "{WORK}\\prompt.txt" > "{AGENT_LOGS}\\transcript.jsonl" 2> "{AGENT_LOGS}\\stderr.log"'
        receipt = {
            "status": "running",
            "return_code": None,
            "started_at": datetime.now(UTC).isoformat(),
        }
        self._record(**receipt)
        try:
            result = await environment.exec(
                command, cwd=WORK, env={**session.env, **env}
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
    ) -> BaseException | None:
        """Stop the plugins, innermost first, then collect. Returns the first
        error a plugin raised while stopping; every plugin is stopped regardless."""
        first: BaseException | None = None
        for plugin in reversed(started):
            try:
                async with asyncio.timeout(_STOP_TIMEOUT):
                    await plugin.on_agent_stop(session)
            # One broken hook must not skip the remaining stops or collection.
            except (Exception, asyncio.CancelledError) as exc:  # noqa: BLE001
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
