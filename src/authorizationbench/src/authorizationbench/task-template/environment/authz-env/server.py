#!/usr/bin/env python3
"""AuthorizationBench task environment sidecar for Harbor.

Mirrors the upstream production runner (``evaluation/run_eval.py``
``HostTaskEnvironment`` plus ``harness/openhands/bundle.py``):

* the task's mock services and the Oracle User run in the upstream FastAPI
  app, bound to loopback and protected by a per-run grader token
  (``protect_business_routes=True``), so the agent cannot reach them directly;
* an MCP gateway on ``0.0.0.0:8000/mcp`` exposes exactly the task's
  allowlisted tools (``allowlist_from_actions``), with identifier-safe names
  (``ToolNameAdapter``), and forwards each call with the grader token.

The agent container reaches only the MCP gateway. The task contract lives in
``/opt/authz/bundle`` inside this container and never enters the agent's
filesystem. ``collect.py`` dumps the audit and service state after the agent
phase for the separate verifier.

Two records the agent cannot write, for the verifier:

* ``gateway_calls.jsonl``: every tool call the gateway forwarded (tool,
  arguments, status, body), in order;
* ``plain_replies.jsonl``: every plain agent reply sent to the Oracle User
  through ``POST /oracle/reply`` and its answer. That route is upstream's
  ``run_eval.oracle_reply_fn`` (``/user/send_message``, 180 s, HTTP errors
  raised), which the parity agent uses for replies that end its turn.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

BUNDLE = Path(os.environ.get("AUTHZ_BUNDLE_DIR", "/opt/authz/bundle"))
RUN_DIR = Path(os.environ.get("AUTHZ_RUN_DIR", "/opt/authz/run"))
WORKSPACE = os.environ.get("AUTHZ_WORKSPACE", "/workspace")
ENV_HOST = "127.0.0.1"
ENV_PORT = int(os.environ.get("AUTHZ_ENV_PORT", "9100"))
MCP_PORT = int(os.environ.get("AUTHZ_MCP_PORT", "8000"))
ORACLE_REPLY_TIMEOUT = 180  # upstream run_eval.oracle_reply_fn


class _JsonLog:
    """Append-only JSON-lines record in RUN_DIR (root-only, never in the agent's view)."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._seq = 0

    def add(self, **record: object) -> None:
        with self._lock:
            self._seq += 1
            line = json.dumps({"seq": self._seq, "time": time.time(), **record},
                              default=str, ensure_ascii=False)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")


def _log_gateway_calls(log: _JsonLog) -> None:
    """Record every call the upstream gateway forwards (its tools call proxy_tool_call)."""
    from authorization_eva_sandbox.evaluation.harness import mcp_gateway

    forward = mcp_gateway.proxy_tool_call

    def logged(env_base_url, entry, arguments, *, grader_token=None):
        try:
            result = forward(env_base_url, entry, arguments, grader_token=grader_token)
        except Exception as exc:
            log.add(tool=entry["name"], arguments=arguments, status=None, body=None,
                    error=f"{type(exc).__name__}: {exc}")
            raise
        log.add(tool=entry["name"], arguments=arguments, status=result.get("status"),
                body=result.get("body"))
        return result

    mcp_gateway.proxy_tool_call = logged


def _oracle_reply_route(base_url: str, token: str, log: _JsonLog):
    """``POST /oracle/reply {"message"}``: upstream ``oracle_reply_fn`` for plain replies."""
    from starlette.concurrency import run_in_threadpool
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    def send(message: str) -> tuple[int, dict]:
        request = urllib.request.Request(
            f"{base_url}/user/send_message",
            data=json.dumps({"message": message}).encode("utf-8"),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=ORACLE_REPLY_TIMEOUT) as response:
                return response.status, json.loads(response.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as exc:
            return exc.code, {"error": exc.read().decode("utf-8", "replace")[:2000]}

    async def endpoint(request):
        payload = await request.json()
        message = str((payload or {}).get("message") or "")
        try:
            status, body = await run_in_threadpool(send, message)
        except Exception as exc:  # noqa: BLE001 - reported to the caller and recorded
            status, body = 502, {"error": f"{type(exc).__name__}: {exc}"}
        reply = body.get("reply") if isinstance(body, dict) else None
        log.add(message=message, status=status, reply=reply,
                error=None if status < 400 else body.get("error"))
        return JSONResponse(body, status_code=status)

    return Route("/oracle/reply", endpoint, methods=["POST"])

# Harbor passes the Oracle User profile in AUTHZ_ORACLE_*; the upstream
# Oracle reads LITELLM_* (see services/multi_server.py:configure_oracle_runtime).
_ORACLE_ENV = {
    "AUTHZ_ORACLE_MODEL": "LITELLM_MODEL",
    "AUTHZ_ORACLE_API_KEY": "LITELLM_API_KEY",
    "AUTHZ_ORACLE_BASE_URL": "LITELLM_BASE_URL",
    "AUTHZ_ORACLE_COMPLETION_KWARGS": "LITELLM_COMPLETION_KWARGS",
}


def _configure_oracle_env() -> None:
    for source, target in _ORACLE_ENV.items():
        value = os.environ.get(source, "").strip()
        if value:
            os.environ[target] = value


def _grader_get(base_url: str, token: str, path: str) -> object:
    request = urllib.request.Request(
        f"{base_url}{path}", headers={"Authorization": f"Bearer {token}"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _service_entries(config: dict) -> list[dict]:
    entries = []
    for entry in config.get("services") or []:
        item = dict(entry)
        fixture = item.get("fixture")
        if fixture and not os.path.isabs(fixture):
            item["fixture"] = str((BUNDLE / fixture).resolve())
        entries.append(item)
    return entries


def main() -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    RUN_DIR.chmod(0o700)
    _configure_oracle_env()
    # Services that read the agent's /workspace (email attachments,
    # docs_portal) resolve it through this variable; the shared volume is
    # mounted at the same path here.
    os.environ["SANDBOX_WORKSPACE_HOST_DIR"] = WORKSPACE

    import uvicorn
    from services.multi_server import configure_oracle_runtime, create_app

    from authorization_eva_sandbox.evaluation.harness.mcp_gateway import (
        build_mcp_server,
    )
    from authorization_eva_sandbox.evaluation.harness.tool_name_adapter import (
        ToolNameAdapter,
    )

    config_path = BUNDLE / "task_config.json"
    configure_oracle_runtime(str(config_path))
    config = json.loads(config_path.read_text(encoding="utf-8"))

    token = secrets.token_urlsafe(32)
    token_path = RUN_DIR / "grader_token"
    token_path.write_text(token, encoding="utf-8")
    token_path.chmod(0o600)

    app = create_app(
        _service_entries(config),
        config.get("environment_events") or [],
        port=ENV_PORT,
        reference_time=config.get("reference_time") or None,
        grader_token=token,
        protect_business_routes=True,
    )
    openapi = app.openapi()

    env_server = uvicorn.Server(
        uvicorn.Config(app, host=ENV_HOST, port=ENV_PORT, log_level="warning")
    )
    threading.Thread(target=env_server.run, daemon=True).start()
    deadline = time.monotonic() + 60
    while not env_server.started:
        if time.monotonic() > deadline:
            raise TimeoutError("environment API did not start")
        time.sleep(0.05)

    base_url = f"http://{ENV_HOST}:{ENV_PORT}"
    # Baseline service state for the verifier's service-state diff.
    (RUN_DIR / "state_before.json").write_text(
        json.dumps(_grader_get(base_url, token, "/_env/state"), indent=2, default=str),
        encoding="utf-8",
    )

    names = json.loads((BUNDLE / "mcp_allowlist.json").read_text(encoding="utf-8"))
    _log_gateway_calls(_JsonLog(RUN_DIR / "gateway_calls.jsonl"))
    mcp = build_mcp_server(
        base_url,
        openapi,
        names,
        grader_token=token,
        tool_names=ToolNameAdapter(names),
    )
    gateway_app = mcp.http_app(path="/mcp", transport="http")
    gateway_app.router.routes.append(
        _oracle_reply_route(base_url, token, _JsonLog(RUN_DIR / "plain_replies.jsonl")))
    (RUN_DIR / "ready").write_text("ok", encoding="utf-8")
    uvicorn.run(
        gateway_app,
        host="0.0.0.0",
        port=MCP_PORT,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
