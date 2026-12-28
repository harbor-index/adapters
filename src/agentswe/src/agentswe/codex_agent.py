from __future__ import annotations

import asyncio
import base64
import json
import shlex
import subprocess
import sys
import tempfile
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from harbor.agents.installed.base import NonZeroAgentExitCodeError, with_prompt_template
from harbor.agents.installed.codex import CodexOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from pydantic import Field

from .codex_builder.codex_provider_agent import ProviderCodex

GENERATOR = Path(__file__).resolve().parent / "codex_builder" / "gen_codex_config.py"
# The evaluator sidecar runs upstream's builder role broker and writes its per-trial client token here.
BROKER_URL = "http://evaluator:18083/v1"
BROKER_TOKEN_FILE = "/run/agentswe-controller/builder-token"
TOKEN_ENV = "AGENTSWE_BUILDER_API_KEY"
# Upstream's Optimization runner settings for its Builder continuation (agentswe/runners/optimization_native_v1.py:
# AGENTSWE_BUILDER_CONTINUATION_POLL_SEC, AGENTSWE_BUILDER_CONTINUATION_MAX_ATTEMPTS).
CONTINUATION_POLL_SEC = 60
MAX_CONTINUATIONS = 20
# How the session ended, for the task's verifier: "started" (it never ended properly: a provider or configuration
# failure), "completed" or "session_limit". Upstream ends a run whose Builder failed without a score. Any Builder agent
# can write this record; without one a run is scored only once the Builder has submitted.
SESSION_FILE = "agentswe_session.json"
CONTINUATION_FILE = "builder_continuation_state.json"


class AgentSWECodexOptions(CodexOptions):
    context_window: int | None = Field(
        default=None,
        description="Prompt window for a builder model outside the AgentSWE-Lite catalog.",
    )


class AgentSWECodex(ProviderCodex):
    """AgentSWE's Builder harness (upstream builders/codex: ProviderCodex) on Harbor 0.27.

    Codex 0.144.1 runs with the AgentSWE-Lite model catalog and provider config from upstream's
    gen_codex_config.py and reaches the model only through the task's builder broker, so it never holds a
    provider key. ``reasoning_effort`` is the Codex catalog level (default ``max``); the builder broker pins the
    provider's own spelling from AGENTSWE_BUILDER_EFFORT. When the session limit cancels the run, upstream's
    ProviderCodex._stop_session_processes stops every Builder process before the freeze. In an Optimization task
    the session continues as upstream's ResumableCodex continues it, until the required dev rounds are frozen.
    """

    options_model = AgentSWECodexOptions
    _session_stopped = False
    # The task's agentswe_builder_native_dir: a one-stop that reads the Builder's native Codex session (OpenClaw)
    # gets the stream and the sessions there too.
    _native_dir: str | None = None

    @staticmethod
    def name() -> str:
        return "agentswe-codex"

    def _generate_config(self, model: str, catalog_path: str, out_dir: Path) -> None:
        command = [
            sys.executable, str(GENERATOR), "--model", model, "--effort", self.options.reasoning_effort or "max",
            "--provider-type", "broker", "--base-url", BROKER_URL, "--catalog-path", catalog_path,
            "--env-key", TOKEN_ENV, "--out-dir", str(out_dir),
        ]
        if self.options.context_window:
            command += ["--context-window", str(self.options.context_window)]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            raise ValueError("Codex config generation failed:\n" + (result.stdout + result.stderr)[-1500:])

    @with_prompt_template
    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        # Upstream runs the Optimization Builder with ResumableCodex and the Creation Builder with one turn.
        task = environment.environment_dir.parent / "task.toml"
        metadata = tomllib.loads(task.read_text(encoding="utf-8"))["metadata"]
        self._native_dir = metadata.get("agentswe_builder_native_dir")
        await self._write_state(environment, {"status": "started"}, SESSION_FILE)
        try:
            if metadata["agentswe_family"] == "optimization":
                await self._run_resumable(instruction, environment, metadata["agentswe_max_dev_rounds"])
            else:
                await self._turn(instruction, environment)
        except asyncio.CancelledError:
            await self._write_state(environment, {"status": "session_limit"}, SESSION_FILE)
            raise
        await self._write_state(environment, {"status": "completed"}, SESSION_FILE)

    async def _run_resumable(self, instruction: str, environment: BaseEnvironment, max_rounds: int) -> None:
        """Upstream's Optimization Builder harness (builders/codex/resumable_codex_agent.py ResumableCodex): Codex may
        return before the controller has frozen the required dev rounds; wait while an evaluation is active, then
        resume the same native session (`codex exec resume --last`), at most MAX_CONTINUATIONS times. The session limit
        also lands between turns, while a Builder job may still be editing the workspace: every Builder process is
        stopped then too."""
        try:
            state = {"schema_version": "1.0", "status": "watching", "continuation_count": 0, "max_rounds": max_rounds,
                     "events": []}
            await self._write_state(environment, state)
            failure = await self._resumable_turn(instruction, environment)
            count = 0
            while True:
                result = await self.exec_as_agent(environment, command="submit_dev_candidate --progress")
                progress = json.loads(result.stdout)
                if progress.get("http_status") != 200:
                    raise RuntimeError(f"Builder continuation progress HTTP error: {progress}")
                accepted = int(progress.get("accepted_rounds", 0) or 0)
                if progress.get("frozen") is True or accepted >= max_rounds:
                    state.update({"status": "completed", "accepted_rounds": accepted})
                    await self._write_state(environment, state)
                    return
                if progress.get("environment_repair_required") is True:
                    state.update({"status": "blocked_environment_repair", "accepted_rounds": accepted,
                                  "error": progress.get("environment_repair_error")})
                    await self._write_state(environment, state)
                    return
                if progress.get("active_submission_id") is not None:
                    state.update({"status": "waiting_for_evaluator", "accepted_rounds": accepted})
                    await self._write_state(environment, state)
                    await asyncio.sleep(CONTINUATION_POLL_SEC)
                    continue
                count += 1
                if count > MAX_CONTINUATIONS:
                    state.update({"status": "continuation_exhausted", "accepted_rounds": accepted})
                    await self._write_state(environment, state)
                    # The last turn's own failure is the session's cause when it failed.
                    if failure is not None:
                        raise failure
                    raise RuntimeError(
                        f"Builder returned before required dev rounds; continuation attempts exhausted at {count - 1}")
                state["events"].append({"continuation": count, "accepted_rounds_before": accepted,
                                        "resumed_at": datetime.now(timezone.utc).isoformat()})
                state.update({"status": "resuming", "continuation_count": count})
                await self._write_state(environment, state)
                self._resume = True
                try:
                    failure = await self._resumable_turn(instruction, environment)
                finally:
                    self._resume = False
        except asyncio.CancelledError:
            await self._stop_session_processes(environment)
            raise

    async def _resumable_turn(self, instruction: str, environment: BaseEnvironment) -> NonZeroAgentExitCodeError | None:
        """A turn of the resumable session, and its failure if it failed. Upstream's ProviderCodex tees the Codex stream
        on Harbor 0.20, which runs commands without pipefail, so a failed turn (a provider outage) returns like an early
        one and ResumableCodex goes on to its progress query; Harbor 0.27 runs them with pipefail, so the failure is
        caught here instead."""
        try:
            await self._turn(instruction, environment)
        except NonZeroAgentExitCodeError as error:
            self.logger.warning("Builder turn failed; continuing with the progress query: %s", str(error)[-2000:])
            return error
        return None

    async def _stop_session_processes(self, environment: BaseEnvironment) -> None:
        # A cancel inside a turn reaches the turn's handler and then the session's: the processes are stopped, and
        # upstream's stop evidence written, once.
        if not self._session_stopped:
            self._session_stopped = True
            await super()._stop_session_processes(environment)

    async def _write_state(self, environment: BaseEnvironment, state: dict, name: str = CONTINUATION_FILE) -> None:
        encoded = base64.b64encode(json.dumps(state, ensure_ascii=False, sort_keys=True).encode()).decode()
        path = shlex.quote(f"{self.environment_logs_dir.as_posix()}/{name}")
        await self.exec_as_agent(environment, command=f"printf '%s' '{encoded}' | base64 -d > {path}")

    async def _turn(self, instruction: str, environment: BaseEnvironment) -> None:
        """One Codex turn; with `_resume` set, it continues the native session saved in the logs directory."""
        if not self.model_name:
            raise ValueError("Model name is required")
        model = self.model_name.split("/")[-1]
        codex_home = self._REMOTE_CODEX_HOME
        logs_dir = self.environment_logs_dir.as_posix()
        # Where the Codex stream and sessions go: the logs directory, and the task's native directory if it has one.
        copies = [logs_dir, *([self._native_dir] if self._native_dir else [])]
        env = {"CODEX_HOME": codex_home.as_posix()}
        await self._ensure_agent_owned_dir(environment, codex_home)
        await self.exec_as_agent(environment, command="mkdir -p " + " ".join(map(shlex.quote, copies)), env=env)
        with tempfile.TemporaryDirectory(prefix="agentswe-codex-") as tmp:
            catalog = (codex_home / "models.json").as_posix()
            self._generate_config(model, catalog, Path(tmp))
            await self._upload_agent_owned_file(environment, Path(tmp) / "config.toml", (codex_home / "config.toml").as_posix())
            await self._upload_agent_owned_file(environment, Path(tmp) / "model_catalog.json", catalog)

        cli_flags = self.build_cli_flags()
        output = " ".join(shlex.quote(f"{directory}/{self._OUTPUT_FILENAME}") for directory in copies)
        if self._resume:
            sessions = shlex.quote(f"{logs_dir}/sessions")
            await self.exec_as_agent(
                environment,
                command=(f"[ -d {sessions} ] || {{ echo 'Cannot resume Codex: no previous session logs found' >&2; "
                         f'exit 1; }}; rm -rf "$CODEX_HOME/sessions" && cp -R {sessions} "$CODEX_HOME/sessions"'),
                env=env,
            )
        try:
            await self.exec_as_agent(
                environment,
                command=(
                    "if [ -s ~/.nvm/nvm.sh ]; then . ~/.nvm/nvm.sh; fi; "
                    # The evaluator writes the token once its builder broker is up.
                    f"for _ in $(seq 300); do [ -s {BROKER_TOKEN_FILE} ] && break; sleep 1; done; "
                    f'{TOKEN_ENV}="$(cat {BROKER_TOKEN_FILE})"; export {TOKEN_ENV}; '
                    f"codex exec {'resume --last ' if self._resume else ''}"
                    "--dangerously-bypass-approvals-and-sandbox --skip-git-repo-check "
                    f"--model {shlex.quote(model)} --json {cli_flags + ' ' if cli_flags else ''}"
                    f"-- {shlex.quote(instruction)} 2>&1 </dev/null | tee {output}"
                ),
                env=env,
            )
        except asyncio.CancelledError:
            # Harbor's session limit cancels the wait; stop every Builder process before the freeze.
            await self._stop_session_processes(environment)
            raise
        finally:
            try:
                await self.exec_as_agent(
                    environment,
                    command=(
                        f"mkdir -p {shlex.quote(logs_dir)}\n"
                        'if [ -d "$CODEX_HOME/sessions" ]; then\n'
                        + "".join(f"  rm -rf {shlex.quote(directory + '/sessions')}\n"
                                  f'  cp -R "$CODEX_HOME/sessions" {shlex.quote(directory + "/sessions")}\n'
                                  for directory in copies)
                        + "fi"
                    ),
                    env=env,
                    timeout_sec=60,
                )
            except Exception:
                # As upstream: the trajectory copy is evidence only and never fails the session.
                self.logger.warning("copying the Codex sessions failed", exc_info=True)
