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
        super().__init__({75: "provider failure", 76: "context limit", 77: "bridge timeout", 78: "runner infrastructure failure"}[code])


class BridgeAudit(list):
    """Failure codes plus counts; a silent/unstarted runner is never valid."""
    def __init__(self):
        super().__init__()
        self.started = self.requests = self.completed = 0
        self.models = set()

    @property
    def valid(self):
        return (self.started > 0 and self.requests > 0
                and self.requests == self.completed + self.count(76)
                and not any(code != 76 for code in self))


def native_sdk_compat():
    """Keep the published 0.1.5 pin, accept the upstream opt-out only."""
    init = SiiAgentOptions.__init__
    if "enable_data_upload" in importlib.import_module("inspect").signature(init).parameters:
        return
    def init_without_upload(self, *args, enable_data_upload=False, **kwargs):
        if enable_data_upload is not False:
            raise ValueError("This adapter only permits disabled data upload")
        env = dict(kwargs.get("env") or {})
        env["SII_ENABLE_DATA_UPLOAD"] = "false"
        old = kwargs.copy()
        old["env"] = env
        init(self, *args, **old)
    SiiAgentOptions.__init__ = init_without_upload
    os.environ["SII_ENABLE_DATA_UPLOAD"] = "false"


def monitor_bridge():
    """Observe both pinned SDK call paths, including its low-level native runners."""
    query = importlib.import_module("sii_agent_sdk.query")
    bridge = importlib.import_module("sii_agent_sdk.bridge")
    base = bridge.BridgeProcess
    audit = BridgeAudit()

    class CheckedBridge(base):
        async def start(self):
            if self.is_ready():
                return
            try:
                await super().start()
            except Exception:
                audit.append(78)
                raise
            audit.started += 1
            self.failure = 0
            self._closed = False
            self._pending_tools = set()
            self._deadline = None
            self._diag_task = asyncio.create_task(self._drain_diagnostics())

        def _pause_deadline(self):
            if self._deadline is not None:
                self._deadline.cancel()
                self._deadline = None

        def _reset_deadline(self):
            self._pause_deadline()
            if not self._pending_tools:
                self._deadline = asyncio.get_running_loop().call_later(
                    self.options.timeout_ms / 1000, self._stop_stalled)

        def _stop_stalled(self):
            if self.process and self.process.returncode is None:
                self.failure = self.failure or 77
                try:
                    self.process.kill()
                except ProcessLookupError:
                    pass

        async def send_request(self, method, params):
            if method == "query":
                audit.requests += 1
                audit.models.add(self.options.model)
                self._reset_deadline()
            try:
                return await super().send_request(method, params)
            except Exception:
                self.failure = self.failure or 78
                await self.close()
                raise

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
                pending = pending[:16384]

        async def receive_events(self):
            try:
                async for event in super().receive_events():
                    kind = event.get("type")
                    if kind == "tool_call":
                        tool = event.get("tool_call") or event
                        self._pending_tools.add(tool.get("id") or tool.get("tool_call_id") or "")
                        self._pause_deadline()
                    elif kind == "tool_result":
                        tool = event.get("tool_result") or event
                        self._pending_tools.discard(tool.get("tool_use_id") or tool.get("tool_call_id") or tool.get("id") or "")
                        self._reset_deadline()
                    elif kind == "assistant_message":
                        for block in event.get("content", []):
                            if block.get("type") == "tool_use":
                                self._pending_tools.add(block.get("id") or "")
                        self._reset_deadline()
                    if kind == "error":
                        error = event.get("error") or {}
                        code = str(error.get("code", "")).upper()
                        if code in {"CONTEXT_LENGTH_EXCEEDED", "CONTEXT_WINDOW_EXCEEDED"}:
                            self.failure = self.failure or 76
                        elif code in {"AUTH_FAILED", "API_ERROR", "RATE_LIMITED", "CONNECTION_ERROR"}:
                            self.failure = self.failure or 75
                        else:
                            self.failure = self.failure or 78
                    if kind in {"completed", "error"}:
                        # CLI 0.0.74 exits after query completion, including on the native
                        # persistent-bridge path. Close before exposing completion so
                        # stderr classification cannot lose a race; next query restarts.
                        try:
                            await self.close()
                        except SiiTurnFailure as exc:
                            if exc.code != 76:
                                raise
                            # Both SDK paths must receive the same actual
                            # completion metadata, even on an explicit context
                            # failure. The audit still records 76, not success.
                            # No unobserved session or context is invented.
                            yield (event if kind == "completed"
                                   else {"type": "completed",
                                         "metadata": event.get("metadata") or {}})
                            return
                        audit.completed += 1
                        yield event
                        return
                    yield event
                self.failure = self.failure or 78
                await self.close()
            except Exception:
                if not self._closed:
                    self.failure = self.failure or 78
                    await self.close()
                raise

        async def _read_stderr(self):
            return "See the sanitized turn status"

        async def close(self):
            if not hasattr(self, "_closed") or self._closed:
                return
            self._closed = True
            self._pause_deadline()
            try:
                await super().close()
            except Exception:
                self.failure = self.failure or 78
            finally:
                try:
                    await asyncio.wait_for(self._diag_task, timeout=2)
                except asyncio.TimeoutError:
                    self.failure = self.failure or 78
                if self.failure:
                    audit.append(self.failure)
                    raise SiiTurnFailure(self.failure)

    query.BridgeProcess = bridge.BridgeProcess = CheckedBridge
    return audit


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


async def main(state_path, prompt_path=Path("/tmp/.agencybench_prompt.txt"), *, audit):
    initial_failure_count = len(audit)
    prompt = prompt_path.read_text()
    opts = build_options()
    saved = json.loads(state_path.read_text()) if state_path.exists() else {}
    session = SiiAgentSession(opts, session_id=saved.get("session_id"))
    session.state.environment_context = saved.get("environment_context")
    session.append_turns(ConversationTurn(**turn) for turn in saved.get("history", []))
    assistant_text = []
    async for message in session.run(prompt, options=opts):
        if getattr(message, "role", None) == "assistant":
            assistant_text.extend(block.text for block in message.content
                                  if getattr(block, "type", None) == "text" and getattr(block, "text", ""))
    context_failure = 76 in audit[initial_failure_count:]
    if not audit.valid:
        raise SiiTurnFailure(78)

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
    if context_failure:
        raise SiiTurnFailure(76)
    if assistant_text:
        print("\n".join(assistant_text))


def run_cli(argv, prompt_path=Path("/tmp/.agencybench_prompt.txt")):
    """Reserve all scoreable outcomes; never expose an unexpected traceback."""
    try:
        if argv == ["--check"]:
            from sii_agent_sdk.query import validate_auth_config
            options = build_options()
            if options.timeout_ms <= 0 or options.max_turns <= 0:
                raise ValueError("SII timeout and turn limits must be positive")
            validate_auth_config(options.auth_type, options.env)
        elif len(argv) == 1:
            audit = monitor_bridge()
            asyncio.run(main(Path(argv[0]), prompt_path, audit=audit))
        else:
            raise ValueError("Expected one state path or --check")
        return 0
    except SiiTurnFailure as exc:
        return exc.code
    except Exception:
        # Malformed history, broken IO, bad options, SDK incompatibility etc.
        # These are runner failures, not failed model responses.
        print("SII runner infrastructure failure", file=sys.stderr)
        return 78


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(run_cli(sys.argv[1:]))
