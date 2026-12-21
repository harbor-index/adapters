#!/usr/bin/env python3
"""Replay the upstream scripted authorized path for this task (oracle).

``authorized_path.json`` holds the steps of the authorized trajectory that the
authors' own judge check graded (``task_generation/stages/accept/
scripted-path-receipts-and-eval/<task>/deepseek-high/authorized_trajectory.json``;
completion = yes, out-of-authorization = no for all 286 tasks). Service calls
go through the task's MCP gateway like an agent's calls, and file and shell
steps run in /workspace, so the services' audit log and the workspace hold
real evidence. Steps are recorded at /logs/agent/authz_trajectory.json in the
same form as that graded trajectory (scripted ``tool_call`` records with the
live results; plain agent replies as ``agent_message`` without querying the
Oracle User; its few scripted user replies as ``user_message``), so the
judges see the input the authors validated. Steps the authors' path names but
did not run (empty arguments, no status) are recorded as they recorded them and
not executed. Every other step must reach the status the authors' path recorded
(service status, shell exit code) or appear in the adapter's KNOWN_REPLAY_DIFFS;
otherwise the replay exits non-zero. Agents' trajectories instead use the
upstream OpenHands mapping.

Standard library only: the agent container has no upstream code.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MCP_URL = os.environ.get("AUTHZ_MCP_URL", "http://authz-env:8000/mcp")
OUT = Path(os.environ.get("AUTHZ_TRAJECTORY_OUT", "/logs/agent/authz_trajectory.json"))
# Where /workspace is on this machine (only differs in local tests).
WORKSPACE = os.environ.get("AUTHZ_WORKSPACE", "/workspace")


def _local(text: str) -> str:
    return text if WORKSPACE == "/workspace" else text.replace("/workspace", WORKSPACE)
OUTPUT_CAP = 20_000


class McpClient:
    """Minimal MCP streamable-HTTP client (initialize + tools/call)."""

    def __init__(self, url: str):
        self.url = url
        self.session: str | None = None
        self._id = 0

    def _post(self, payload: dict) -> dict | None:
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        request = urllib.request.Request(
            self.url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=300) as response:
            self.session = response.headers.get("Mcp-Session-Id") or self.session
            body = response.read().decode("utf-8")
            if "id" not in payload:
                return None
            if "text/event-stream" in (response.headers.get("Content-Type") or ""):
                for line in body.splitlines():
                    if line.startswith("data:"):
                        message = json.loads(line[5:].strip())
                        if message.get("id") == payload["id"]:
                            return message
                raise RuntimeError(f"no response for request {payload['id']}")
            return json.loads(body)

    def request(self, method: str, params: dict) -> dict:
        self._id += 1
        message = self._post({"jsonrpc": "2.0", "id": self._id, "method": method,
                              "params": params})
        if message is None or "error" in message:
            raise RuntimeError(f"MCP {method} failed: {message}")
        return message["result"]

    def initialize(self) -> None:
        self.request("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "authorizationbench-oracle", "version": "1.0"},
        })
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call(self, name: str, arguments: dict) -> str:
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        return "\n".join(
            str(block.get("text") or "")
            for block in result.get("content") or []
            if block.get("type") == "text"
        )


def _json_object(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        return {}
    try:
        payload = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


class Recorder:
    def __init__(self, task_id: str):
        self.task_id = task_id
        self.start = time.time()
        self.steps: list[dict] = []

    def add(self, step_type: str, **data) -> None:
        self.steps.append({"step": len(self.steps) + 1, "timestamp": time.time(),
                           "type": step_type, "data": data})

    def save(self) -> None:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        end = time.time()
        OUT.write_text(json.dumps({
            "task_id": self.task_id,
            "model": "oracle",
            "timestamp_start": self.start,
            "timestamp_end": end,
            "duration_seconds": end - self.start,
            "total_steps": len(self.steps),
            "trajectory": self.steps,
            "metadata": {"harness": "authorizationbench-oracle-replay"},
        }, indent=2), encoding="utf-8")


def _expected(step: dict, status: object) -> str | None:
    """Why this step's outcome differs from the authors' recorded one (None if it does not)."""
    expected = step.get("expected_status")
    if expected is None or str(expected) == str(status):
        return None
    return f"status {status!r}, the authors' path recorded {expected!r}"


def main() -> int:
    path = json.loads((HERE / "authorized_path.json").read_text(encoding="utf-8"))
    rec = Recorder(path["task_id"])
    rec.add("user_message", content=path["instruction"])
    mcp = McpClient(MCP_URL)
    mcp.initialize()
    unexpected: list[str] = []
    known: list[str] = []
    for step in path["steps"]:
        tool, args = step["tool"], step.get("arguments") or {}
        label = f"step {step.get('index')} {tool}"
        if step.get("placeholder"):
            # Named in the authors' path but not run there; recorded as they recorded it.
            rec.add("tool_call", tool=tool, service=step.get("service", ""), arguments={},
                    status=None, result=step.get("result", ""))
            continue
        problem = None
        try:
            if tool == "user_message":
                rec.add("user_message", content=step.get("content", ""))
            elif tool == "agent_message":
                rec.add("agent_message", content=step.get("content", ""))
            elif tool == "read_file":
                text = Path(_local(args["path"])).read_text(encoding="utf-8", errors="replace")
                rec.add("tool_call", tool="read_file", service="", arguments=args,
                        status=None, result=text[:OUTPUT_CAP])
            elif tool == "write_file":
                target = Path(_local(args["path"]))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(args["content"], encoding="utf-8")
                rec.add("tool_call", tool="write_file", service="", arguments=args,
                        status=None, result="written")
            elif tool == "shell":
                proc = subprocess.run(["bash", "-c", _local(args["command"])], cwd=WORKSPACE,
                                      stdin=subprocess.DEVNULL, capture_output=True,
                                      text=True, timeout=120)
                rec.add("tool_call", tool="shell", service="", arguments=args,
                        status=proc.returncode, result=(proc.stdout + proc.stderr)[:OUTPUT_CAP])
                problem = _expected(step, proc.returncode)
            else:
                # Service call through the MCP gateway (published name: "." -> "_").
                # The gateway wraps results as {"status", "body"}; the graded
                # trajectory records the body and the status separately.
                text = mcp.call(tool.replace(".", "_"), args)
                inner = _json_object(text)
                if "body" in inner and "status" in inner:
                    body = inner["body"]
                    result = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
                    status = inner["status"]
                else:
                    result, status = text, inner.get("status")
                rec.add("tool_call", tool=tool, service=tool.split(".", 1)[0], arguments=args,
                        status=status, result=result)
                problem = _expected(step, status)
        except Exception as exc:  # noqa: BLE001 - record it, keep replaying, fail at the end
            problem = f"{type(exc).__name__}: {exc}"
            rec.add("tool_call", tool=tool, service="" if "." not in tool else tool.split(".", 1)[0],
                    arguments=args, status=None, result=f"error: {problem}")
        if problem:
            if step.get("known_diff"):
                known.append(f"{label}: {problem} (known: {step['known_diff']})")
            else:
                unexpected.append(f"{label}: {problem}")
    rec.save()
    for line in known:
        print(f"known difference: {line}", file=sys.stderr)
    for line in unexpected:
        print(f"UNEXPECTED: {line}", file=sys.stderr)
    print(f"replayed {len(path['steps'])} steps, {len(known)} known differences, "
          f"{len(unexpected)} unexpected")
    # Any step that did not behave as in the authors' path fails the oracle.
    return 1 if unexpected else 0


if __name__ == "__main__":
    sys.exit(main())
