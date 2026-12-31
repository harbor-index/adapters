"""ClawArena round runner: the agent that plays ClawArena's conversation, one message at a time.

A Harbor agent that wraps a resume-capable Harbor agent (default claude-code) and
plays the part of upstream ClawArena's Claude Code engine
(``clawarena/engines/claude_code/engine.py``): for every message the quizmaster
sidecar publishes, it runs the inner agent once and sends back the reply with
``quiz answer``. Questions, checks and updates stay in the sidecar.

Session handling follows upstream, driven by the ``session_id`` that upstream's own
loop attaches to each message:
  * non-empty (the 6 pre-seeded scenarios): one continuing session. The task ships
    the seeded opening as ``trajectory.json``; Harbor calls ``load()``, so the first
    message seeds that session and resumes it, later messages resume it again.
  * empty (the other 6): a new session for every message, as upstream starts the
    Claude Code SDK without ``resume`` in that case.
  * ``kind == "compact"``: upstream's periodic ``/compact`` (after round 25 by
    default), sent into the continuing session.
Reply = the text of every assistant message of the turn, joined with newlines, as
upstream builds it from the SDK stream (engine.py ``answer_parts``). If the inner
agent fails, the reply is "" and the loop continues, as upstream records a failed
round and moves on.

System prompt: upstream never sets one, and claude-agent-sdk then starts Claude Code
with ``--system-prompt ""`` (every SDK release of upstream's active period), so the
Claude Code runner passes the same flag on every call. Auto-memory is left at Claude
Code's default, as upstream left it.

usage (from the adapters repo root):
    PYTHONPATH="$PWD/src/clawarena" harbor run -p datasets/clawarena \
        -a clawarena_round_runner:ClaudeCodeRunner -m anthropic/<model>

Harbor resolves the model connection from the agent *class* before construction, so
there is one small subclass per inner agent carrying that agent's connection spec.
"""
from __future__ import annotations

import json
import secrets
import traceback
from pathlib import Path
from typing import ClassVar

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.factory import AgentFactory
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.agent.name import AgentName


def stream_reply(stream_text: str) -> str:
    """Join the text blocks of every assistant message in a stream-json transcript."""
    parts: list[str] = []
    for line in stream_text.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") != "assistant":
            continue
        for block in (event.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
    return "\n".join(parts)


class RoundRunner(BaseAgent):
    # Connection options are forwarded to the inner agent, which validates them.
    # load_atif_trajectory: the task's trajectory.json (seeded opening) is handed on.
    capabilities = AgentCapabilities(base_url=True, reasoning_effort=True,
                                     load_atif_trajectory=True)
    INNER: ClassVar[str] = ""

    # Extra CLI flags for every call of the inner agent (appended to its own flags).
    INNER_FLAGS: ClassVar[str] = ""
    # Tools the inner agent may never use (merged into its own disallowed_tools option).
    INNER_DISALLOWED_TOOLS: ClassVar[tuple[str, ...]] = ()
    # A file in the task container copied to the inner agent's config dir as settings.json
    # before the first turn (claude-code: $CLAUDE_CONFIG_DIR/settings.json).
    INNER_SETTINGS_FROM: ClassVar[str] = ""

    def __init__(self, logs_dir: Path, **kwargs):
        super().__init__(logs_dir=logs_dir, **kwargs)
        inner_cls = AgentFactory.get_agent_class(AgentName(self.INNER))
        if not inner_cls.capabilities.resume:
            raise ValueError(f"inner agent {self.INNER!r} cannot resume a conversation")
        if self.INNER_FLAGS:
            inner_cls = _with_flags(inner_cls, self.INNER_FLAGS)
        self.inner = inner_cls(logs_dir=logs_dir, **kwargs)
        self.inner_name = self.INNER
        if self.INNER_DISALLOWED_TOOLS:
            current = [t for t in (self.inner.options.disallowed_tools or "").split(",") if t]
            extra = [t for t in self.INNER_DISALLOWED_TOOLS if t not in current]
            self.inner.options.disallowed_tools = ",".join([*current, *extra])

    @staticmethod
    def name() -> str:
        return "clawarena-round-runner"

    def version(self) -> str:
        return f"0.2+{self.inner_name}"

    async def setup(self, environment: BaseEnvironment) -> None:
        await self.inner.setup(environment)
        if self.INNER_SETTINGS_FROM:
            # Before the agent's first turn, so the copy is the task's own file.
            src = self.INNER_SETTINGS_FROM
            dst = (self.inner.environment_logs_dir / "sessions").as_posix()
            r = await environment.exec(
                f'if [ -f "{src}" ]; then mkdir -p "{dst}" && cp "{src}" "{dst}/settings.json"; fi')
            if r.return_code != 0:
                raise RuntimeError(f"could not install {src} as the agent's settings: {r.stderr}")

    def populate_context_post_run(self, context: AgentContext) -> None:
        self.inner.populate_context_post_run(context)

    # --- quiz protocol ------------------------------------------------------
    async def _quiz(self, environment, args: str, reply: str | None = None) -> dict:
        # The per-trial secret goes to `quiz` in this call's environment only: it is never
        # written into the agent's container, so the agent cannot answer for the runner.
        env = {"QUIZ_SECRET": self._secret}
        if reply is not None:
            env["QUIZ_REPLY"] = reply
        cmd = (f'printf "%s" "$QUIZ_REPLY" | quiz --json {args} -' if reply is not None
               else f"quiz --json {args}")
        r = await environment.exec(cmd, env=env, timeout_sec=3600)
        resp = json.loads((r.stdout or "").strip().splitlines()[-1])
        if resp.get("error") and resp.get("status") != "done":
            # The quizmaster refused the runner's own request (e.g. a stale seq): the
            # conversation is no longer the one being graded, so stop loudly.
            raise RuntimeError(f"quizmaster refused `quiz {args}`: {resp['error']}")
        return resp

    # --- reading the inner agent's reply --------------------------------------
    async def _sync_logs(self, environment: BaseEnvironment) -> None:
        """Make the inner agent's logs readable on the host, as Harbor does after a run."""
        src = self.inner.environment_logs_dir
        if environment.is_path_mounted(src, self.logs_dir):
            await environment.prepare_logs_for_host()
        else:
            await environment.download_dir(source_dir=src.as_posix(), target_dir=self.logs_dir)

    async def _reply(self, environment: BaseEnvironment, context: AgentContext, n: int) -> str:
        logs = self.inner.environment_logs_dir.as_posix()
        if self.inner_name == AgentName.CLAUDE_CODE.value:
            # claude-code tees its stream-json output to claude-code.txt (overwritten
            # each run): the same event stream upstream's SDK loop reads.
            r = await environment.exec(
                f"cp {logs}/claude-code.txt {logs}/round-{n:02d}.claude-code.txt "
                f"2>/dev/null; cat {logs}/claude-code.txt 2>/dev/null || true")
            return stream_reply(r.stdout or "")
        # Other inner agents: every agent text step after the last user step (ATIF).
        await self._sync_logs(environment)
        self.inner.populate_context_post_run(context)
        path = self.logs_dir / "trajectory.json"
        if not path.exists():
            return ""
        steps = json.loads(path.read_text(encoding="utf-8")).get("steps", [])
        last_user = max((i for i, s in enumerate(steps) if s.get("source") == "user"), default=-1)
        parts = []
        for s in steps[last_user + 1:]:
            msg = s.get("message")
            if isinstance(msg, list):
                msg = "".join(p.get("text", "") for p in msg if isinstance(p, dict))
            if s.get("source") == "agent" and isinstance(msg, str) and msg.strip():
                parts.append(msg)
        return "\n".join(parts)

    # --- main loop -------------------------------------------------------------
    async def run(self, instruction: str, environment: BaseEnvironment,
                  context: AgentContext) -> None:
        await self._drive(environment, context, seeded=False)

    async def load(self, instruction: str, environment: BaseEnvironment,
                   context: AgentContext) -> None:
        """Harbor calls this when the task ships trajectory.json (a seeded opening)."""
        await self._drive(environment, context, seeded=True)

    async def _drive(self, environment: BaseEnvironment, context: AgentContext,
                     seeded: bool) -> None:
        transcript: list[dict] = []
        started = False  # has the continuing session been started (seeded scenarios)?
        # Claim the conversation before the agent's first turn: from now on only this
        # secret can read or answer messages.
        self._secret = secrets.token_hex(16)
        await self._quiz(environment, "claim")
        msg = await self._quiz(environment, "next")
        n = 0
        while msg.get("status") == "message":
            n += 1
            kind, session_id = msg.get("kind"), msg.get("session_id", "")
            if bool(session_id) != seeded:
                raise RuntimeError(
                    f"session mismatch: upstream session_id={session_id!r} but the task "
                    f"{'shipped' if seeded else 'did not ship'} trajectory.json")
            entry = {"seq": msg["seq"], "round_id": msg.get("round_id"), "kind": kind,
                     "round_index": msg.get("round_index"),
                     "mode": "continue" if session_id else "new-session"}
            error = None
            try:
                if not session_id:
                    await self.inner.run(msg["message"], environment, context)
                elif not started:
                    started = True
                    await self.inner.load(msg["message"], environment, context)
                else:
                    await self.inner.resume(msg["message"], environment, context)
            except Exception as exc:  # noqa: BLE001 - a failed round must not end the scenario
                error = f"{type(exc).__name__}: {exc}"
                entry["traceback"] = traceback.format_exc()[-4000:]
            reply = "" if (error or kind == "compact") else await self._reply(environment, context, n)
            if error is None and kind == "compact":
                await self._reply(environment, context, n)  # keep the round's log file
            entry.update(reply=reply, error=error)
            transcript.append(entry)
            (self.logs_dir / "runner_transcript.json").write_text(
                json.dumps(transcript, ensure_ascii=False, indent=1), encoding="utf-8")
            msg = await self._quiz(environment, f"answer --seq {msg['seq']}", reply=reply)


def _with_flags(inner_cls: type, flags: str) -> type:
    """Subclass of an installed agent whose CLI call carries extra flags."""
    def build_cli_flags(self) -> str:
        return " ".join(f for f in (inner_cls.build_cli_flags(self), flags) if f)
    return type(inner_cls.__name__, (inner_cls,), {"build_cli_flags": build_cli_flags,
                                                   "__module__": inner_cls.__module__})


def _runner_for(agent: AgentName, **attrs) -> type[RoundRunner]:
    inner_cls = AgentFactory.get_agent_class(agent)
    return type(f"{inner_cls.__name__}Runner", (RoundRunner,), {
        "INNER": agent.value, "MODEL_CONNECTION": inner_cls.MODEL_CONNECTION,
        "__module__": __name__, **attrs})


# Upstream's Claude Code setup (claude_config.json and engine.py):
#  * no system prompt set, so claude-agent-sdk passes --system-prompt "";
#  * disallowed_tools WebFetch and WebSearch, passed to the CLI on every call;
#  * its settings.json copied into the workspace's .claude/ (the quizmaster does that)
#    and into CLAUDE_CONFIG_DIR (data_handlers/claude_code/work_copy.py).
ClaudeCodeRunner = _runner_for(
    AgentName.CLAUDE_CODE,
    INNER_FLAGS="--system-prompt ''",
    INNER_DISALLOWED_TOOLS=("WebFetch", "WebSearch"),
    INNER_SETTINGS_FROM="/app/.claude/settings.json",
)
CodexRunner = _runner_for(AgentName.CODEX)
