"""Run one SII turn, preserving the SDK state between Harbor container exec calls."""
import asyncio
import json
import importlib
import os
import sys
import tempfile
from pathlib import Path

from sii_agent_sdk import SiiAgentOptions, SiiAgentSession
from sii_agent_sdk.session_state import ConversationTurn


class SiiTurnFailure(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__({75: "provider failure", 76: "context limit", 77: "bridge timeout"}[code])


def monitor_bridge():
    """Observe the pinned bridge itself, not arbitrary text in assistant stdout."""
    query = importlib.import_module("sii_agent_sdk.query")
    base = query.BridgeProcess
    failures = []

    class CheckedBridge(base):
        async def start(self):
            await super().start()
            self.failure = 0
            self._diag_task = asyncio.create_task(self._drain_diagnostics())
            self._deadline = None
            self._reset_deadline()

        def _reset_deadline(self):
            if self._deadline is not None:
                self._deadline.cancel()
            self._deadline = asyncio.get_running_loop().call_later(
                self.options.timeout_ms / 1000, self._stop_stalled)

        def _stop_stalled(self):
            if self.process and self.process.returncode is None:
                self.failure = self.failure or 77
                try:
                    self.process.kill()
                except ProcessLookupError:
                    pass

        async def _drain_diagnostics(self):
            reader = getattr(self, "stderr_reader", None)
            pending = b""
            while reader:
                chunk = await reader.read(4096)
                rows = (pending + chunk).split(b"\n")
                pending = rows.pop() if chunk else b""
                for row in rows:
                    if b"[AgentService] Turn " in row and b"failed:" in row:
                        reason = row.split(b"failed:", 1)[1].lower()
                        self.failure = 76 if any(t in reason for t in
                            (b"context_length_exceeded", b"maximum context length",
                             b"context window exceeded")) else 75
                if not chunk:
                    break
                # Never retain unbounded provider diagnostics or emit credentials.
                pending = pending[:16384]

        async def receive_events(self):
            async for event in super().receive_events():
                if event.get("type") in {"assistant_message", "tool_call", "tool_result", "completed"}:
                    self._reset_deadline()
                if event.get("type") == "error":
                    error = event.get("error") or {}
                    code = str(error.get("code", "")).upper()
                    if code in {"AUTH_FAILED", "API_ERROR", "RATE_LIMITED", "CONNECTION_ERROR"}:
                        self.failure = self.failure or 75
                    elif code in {"CONTEXT_LENGTH_EXCEEDED", "CONTEXT_WINDOW_EXCEEDED"}:
                        self.failure = self.failure or 76
                yield event

        async def _read_stderr(self):
            # The dedicated drain is the single consumer of this pipe.
            return "See the sanitized turn status"

        async def close(self):
            try:
                await super().close()
            finally:
                if hasattr(self, "_deadline"):
                    self._deadline.cancel()
                    try:
                        await asyncio.wait_for(self._diag_task, timeout=2)
                    except asyncio.TimeoutError:
                        self.failure = self.failure or 77
                    if self.failure:
                        failures.append(self.failure)
                        raise SiiTurnFailure(self.failure)

    query.BridgeProcess = CheckedBridge
    return failures


def build_options():
    provider = {key: os.environ[key] for key in (
        "OPENAI_API_KEY", "OPENAI_BASE_URL", "SII_OPENAI_API_KEY", "SII_OPENAI_BASE_URL",
        "SII_AGENT_API_KEY", "SII_AGENT_API_BASE_URL", "SII_USERNAME", "SII_PASSWORD",
    ) if os.environ.get(key)}
    model = os.environ["SII_TARGET_MODEL"]
    provider.update(SII_OPENAI_MODEL=model, SII_ENABLE_DATA_UPLOAD="false")
    return SiiAgentOptions(
        cwd="/workspace", yolo=True, model=model, allowed_tools=[], log_events=False,
        auth_type=os.environ.get("SII_AUTH_TYPE", "USE_OPENAI"),
        system_prompt=os.environ.get("SII_SYSTEM_PROMPT", "You are a helpful assistant."),
        max_turns=int(os.environ.get("SII_MAX_TURNS", "1000")),
        timeout_ms=int(os.environ.get("BRIDGE_TIMEOUT_MS", "180000")),
        env=provider,
    )


async def main(state_path, prompt_path=Path("/tmp/.agencybench_prompt.txt")):
    prompt = prompt_path.read_text()
    opts = build_options()
    saved = json.loads(state_path.read_text()) if state_path.exists() else {}
    session = SiiAgentSession(opts, session_id=saved.get("session_id"))
    session.state.environment_context = saved.get("environment_context")
    session.append_turns(ConversationTurn(**turn) for turn in saved.get("history", []))
    assistant_text = []
    async for message in session.run(prompt, options=opts):
        if getattr(message, "type", None) == "error":
            raise RuntimeError("SII turn failed")
        if getattr(message, "role", None) == "assistant":
            assistant_text.extend(block.text for block in message.content
                                  if getattr(block, "type", None) == "text" and getattr(block, "text", ""))

    snapshot = {"session_id": session.session_id,
                "environment_context": session.state.environment_context,
                "history": session.state.to_bridge_history()}
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=state_path.parent,
                                     delete=False) as f:
        temp = Path(f.name)
        try:
            json.dump(snapshot, f)
            f.flush()
            temp.replace(state_path)
        finally:
            temp.unlink(missing_ok=True)
    if assistant_text:
        print("\n".join(assistant_text))


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "--check":
        from sii_agent_sdk.query import validate_auth_config

        options = build_options()
        if options.timeout_ms <= 0 or options.max_turns <= 0:
            raise ValueError("SII timeout and turn limits must be positive")
        validate_auth_config(options.auth_type, options.env)
    else:
        monitor_bridge()
        try:
            asyncio.run(main(Path(sys.argv[1])))
        except SiiTurnFailure as exc:
            sys.exit(exc.code)
