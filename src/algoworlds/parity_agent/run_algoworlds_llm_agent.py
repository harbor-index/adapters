"""Run upstream's AlgoWorlds model loop against a Harbor world runtime.

This is the Harbor side of parity. It executes the *unchanged* upstream
transports (``algoworlds_providers.py``, vendored verbatim) with the same model
profile fields as ``algoworlds evaluate``. The only substitution is the
session object: instead of an in-process ``WorldSession``, ``MCPWorldSession``
forwards each tool call to the task's MCP runtime, which executes it with
upstream's own ``WorldSession``. The system prompt and first user message are
the world's rendered ``environment.md`` and ``user_request.txt``, recovered
verbatim from the task instruction.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import threading
import urllib.request
from concurrent.futures import Future
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

sys.path.insert(0, str(Path(__file__).resolve().parent))
from algoworlds_providers import (  # noqa: E402
    ProviderFailure,
    build_transport,
    load_model_config,
)


def split_instruction(text: str) -> tuple[str, str]:
    """Return the verbatim (environment, request) blocks of a task instruction."""
    environment = re.search(r"<environment>\n(.*)\n</environment>", text, re.DOTALL)
    request = re.search(r"<request>\n(.*)\n</request>", text, re.DOTALL)
    if environment is None or request is None:
        raise SystemExit("instruction has no <environment>/<request> blocks")
    # Upstream renders both prompts with a single trailing newline.
    return environment.group(1) + "\n", request.group(1) + "\n"


class MCPWorldSession:
    """The ``WorldSession`` surface upstream's transports use, served over MCP.

    ``call`` returns the runtime's JSON result unchanged. ``final_decision`` is
    answered by the runtime, which applies upstream's own binding rule (the
    first successful terminal call with a well-formed decision).
    """

    def __init__(self, mcp_url: str, status_url: str) -> None:
        self._mcp_url = mcp_url
        self._status_url = status_url
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._session: ClientSession | None = None
        self._closer: asyncio.Event | None = None
        self._ready: Future[None] = Future()
        self._task = asyncio.run_coroutine_threadsafe(self._serve(), self._loop)
        self._ready.result(timeout=60)
        self.tool_schemas: list[dict[str, Any]] = self._run(self._list_tools())
        self.trajectory: list[dict[str, Any]] = []

    async def _serve(self) -> None:
        try:
            async with streamablehttp_client(self._mcp_url) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self._session = session
                    self._closer = asyncio.Event()
                    self._ready.set_result(None)
                    await self._closer.wait()
        except BaseException as exc:  # surface connection failures to __init__
            if not self._ready.done():
                self._ready.set_exception(exc)
            raise

    def _run(self, coroutine: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(coroutine, self._loop).result(timeout=600)

    async def _list_tools(self) -> list[dict[str, Any]]:
        assert self._session is not None
        listed = await self._session.list_tools()
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": tool.inputSchema,
                },
            }
            for tool in listed.tools
        ]

    async def _call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        assert self._session is not None
        result = await self._session.call_tool(tool, args)
        text = "".join(getattr(block, "text", "") for block in result.content)
        try:
            value = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProviderFailure(f"world runtime returned non-JSON tool output: {text[:200]}") from exc
        if not isinstance(value, dict):
            raise ProviderFailure("world runtime returned a non-object tool result")
        return value

    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        result = self._run(self._call(tool, dict(args)))
        self.trajectory.append({"fn": tool, "args": dict(args), "result": result})
        return result

    @property
    def final_decision(self) -> dict[str, Any] | None:
        with urllib.request.urlopen(self._status_url, timeout=30) as response:
            status = json.loads(response.read().decode("utf-8"))
        return {"submitted": True} if status.get("submitted") else None

    def close(self) -> None:
        if self._closer is not None:
            self._loop.call_soon_threadsafe(self._closer.set)
        try:
            self._task.result(timeout=30)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model-config", type=Path, required=True)
    parser.add_argument("--instruction-file", type=Path, required=True)
    parser.add_argument("--mcp-url", required=True)
    parser.add_argument("--status-url", required=True)
    parser.add_argument("--max-turns", type=int, default=128)
    parser.add_argument("--timeout", type=float, default=1200.0)
    parser.add_argument("--summary-path", type=Path, required=True)
    args = parser.parse_args()

    environment, request = split_instruction(args.instruction_file.read_text(encoding="utf-8"))
    config = load_model_config(args.model_config)
    summary: dict[str, Any] = {"model": config.public_record(), "max_turns": args.max_turns}
    session: MCPWorldSession | None = None
    exit_code = 0
    try:
        session = MCPWorldSession(args.mcp_url, args.status_url)
        transport = build_transport(config, args.timeout)
        run = transport.run(session, environment, request, max_turns=args.max_turns)
        summary.update(status="completed", termination=run.termination, turns=run.turns)
    except Exception as exc:  # noqa: BLE001
        # Upstream records a provider failure as an infrastructure error, not a
        # score. Any other failure of this runner (world runtime unreachable,
        # timeouts) is likewise not the model's result.
        summary.update(status="infrastructure_error", error=f"{type(exc).__name__}: {exc}")
        exit_code = 1
    finally:
        if session is not None:
            summary["tool_call_count"] = len(session.trajectory)
            try:
                summary["submitted"] = session.final_decision is not None
            except Exception as exc:  # noqa: BLE001
                summary["submitted"] = None
                summary.setdefault("error", f"status check failed: {exc}")
                summary["status"] = "infrastructure_error"
                exit_code = 1
            session.close()
        args.summary_path.parent.mkdir(parents=True, exist_ok=True)
        args.summary_path.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
