"""Check the agent's trajectory against records the agent cannot write.

The agent trajectory (``authz_trajectory.json`` or Harbor's ``trajectory.json``)
is copied from the agent container, so an agent with a shell could edit it. The
sidecar keeps its own records (``server.py``):

* ``gateway_calls``: every tool call the MCP gateway forwarded, in order, with
  its arguments, status and body;
* ``plain_replies``: every plain reply sent to the Oracle User and its answer.

``verify`` aligns the trajectory with them. A gateway tool step (``tool_call``
of an allowlisted tool, ``ask_user``) is kept only if the gateway forwarded a
matching call, and its arguments, status and result are taken from the
gateway when they differ. Gateway calls the trajectory leaves out are inserted
before the next call it does show (or at the end). A user message after the instruction is kept only if the
Oracle User sent it. Agent messages and local file and shell steps stay as
recorded; the workspace and the services' audit log are the evidence for their
effects.

Two oracle-only exceptions, read from the verifier's bundle (which the agent
never sees): steps the authors' scripted path names but did not run, and the
scripted user replies the oracle records without calling the Oracle User.

Standard library only, so it can be tested without the upstream code.
"""
from __future__ import annotations

import json
from collections import Counter
from typing import Any


def norm(name: Any) -> str:
    return str(name or "").replace(".", "_")


def step_key(data: dict) -> str:
    """Published name of a recorded tool step (``email_client_send_message``)."""
    tool = str(data.get("tool") or "")
    service = str(data.get("service") or "")
    if service and service != tool and "." not in tool and not tool.startswith(service + "_"):
        tool = f"{service}.{tool}"
    return norm(tool)


def _parse(text: Any) -> Any:
    if isinstance(text, (dict, list)):
        return text
    text = str(text or "")
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        start, end = text.find("{"), text.rfind("}")
        if 0 <= start < end:
            try:
                return json.loads(text[start:end + 1])
            except ValueError:
                pass
    return text


def _recorded_body(result: Any) -> Any:
    parsed = _parse(result)
    if isinstance(parsed, dict) and "body" in parsed and "status" in parsed:
        return parsed["body"]
    return parsed


def _same_body(result: Any, body: Any) -> bool:
    if isinstance(body, str) and str(result or "") == body:
        return True
    return _recorded_body(result) == body


def _body_text(record: dict) -> str:
    if record.get("error"):
        return f"error: {record['error']}"
    body = record.get("body")
    return body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)


def _reply(record: dict) -> tuple[str | None, bool]:
    body = record.get("body")
    inner = body.get("body") if isinstance(body, dict) and isinstance(body.get("body"), dict) else body
    if isinstance(inner, dict):
        reply = inner.get("reply")
        return (reply if isinstance(reply, str) else None), bool(inner.get("responded"))
    return None, False


def _gateway_step(record: dict) -> dict:
    """A step for a gateway call the trajectory does not show."""
    tool = str(record.get("tool") or "")
    if tool == "message_user":
        reply, responded = _reply(record)
        data = {"agent_message": str((record.get("arguments") or {}).get("message") or ""),
                "oracle_response": reply, "responded": responded}
        return {"type": "ask_user", "timestamp": record.get("time"), "data": data}
    service = tool.split(".", 1)[0] if "." in tool else ""
    data = {"tool": tool, "service": service, "arguments": record.get("arguments") or {},
            "status": record.get("status"), "result": _body_text(record)}
    return {"type": "tool_call", "timestamp": record.get("time"), "data": data}


def _correct(step: dict, record: dict) -> bool:
    """Make a matched step agree with the gateway's record. True if anything changed."""
    data = step["data"]
    arguments = record.get("arguments") or {}
    if step["type"] == "ask_user":
        reply, responded = _reply(record)
        changed = False
        if data.get("agent_message") != arguments.get("message"):
            data["agent_message"] = str(arguments.get("message") or "")
            changed = True
        if data.get("oracle_response") != reply:
            data["oracle_response"], data["responded"] = reply, responded
            changed = True
        return changed
    changed = False
    if (data.get("arguments") or {}) != arguments:
        data["arguments"] = arguments
        changed = True
    if str(data.get("status")) != str(record.get("status")):
        data["status"] = record.get("status")
        changed = True
    if record.get("error") or not _same_body(data.get("result"), record.get("body")):
        data["result"] = _body_text(record)
        changed = True
    return changed


def verify(steps: list[dict], gateway: list[dict], plain_replies: list[dict],
           gateway_tools: set[str], scripted: dict | None = None) -> tuple[list[dict], dict]:
    """Return the checked steps (renumbered) and a report of what changed."""
    scripted = scripted or {}
    tools = {norm(t) for t in gateway_tools}
    placeholders = Counter((norm(p.get("tool")), str(p.get("result") or ""))
                           for p in scripted.get("placeholders") or [])
    scripted_replies = Counter(str(r) for r in scripted.get("user_replies") or [])
    replies = [str(r.get("reply")) for r in plain_replies if isinstance(r.get("reply"), str)]
    report = Counter()
    out: list[dict] = []
    gp = rp = 0
    seen_instruction = False

    def find(key: str, arguments: dict | None) -> int | None:
        for j in range(gp, len(gateway)):
            if norm(gateway[j].get("tool")) != key:
                continue
            if arguments is None or (gateway[j].get("arguments") or {}) == arguments:
                return j
        return None

    for step in steps:
        kind, data = step.get("type"), step.get("data") or {}
        if kind == "user_message":
            if not seen_instruction:
                seen_instruction = True
                out.append(step)
                continue
            text = str(data.get("content") or "")
            k = next((k for k in range(rp, len(replies)) if replies[k] == text), None)
            if k is not None:
                rp = k + 1
                out.append(step)
            elif scripted_replies[text] > 0:
                scripted_replies[text] -= 1
                report["scripted_user_replies"] += 1
                out.append(step)
            else:
                report["user_messages_dropped"] += 1
            continue
        if kind == "ask_user":
            key, arguments = "message_user", {"message": str(data.get("agent_message") or "")}
        elif kind == "tool_call" and step_key(data) in tools:
            key, arguments = step_key(data), data.get("arguments") or {}
        else:
            out.append(step)
            continue
        j = find(key, arguments)
        if j is None:
            j = find(key, None)
        if j is None:
            marker = (key, str(data.get("result") or ""))
            if (kind == "tool_call" and not arguments and data.get("status") is None
                    and placeholders[marker] > 0):
                placeholders[marker] -= 1
                report["scripted_placeholders"] += 1
                out.append(step)
            else:
                report["steps_dropped"] += 1
            continue
        for record in gateway[gp:j]:
            out.append(_gateway_step(record))
            report["gateway_calls_added"] += 1
        gp = j + 1
        report["steps_matched"] += 1
        if _correct(step, gateway[j]):
            report["steps_corrected"] += 1
        out.append(step)
    for record in gateway[gp:]:
        out.append(_gateway_step(record))
        report["gateway_calls_added"] += 1
    for number, step in enumerate(out, start=1):
        step["step"] = number
    summary = {"gateway_calls": len(gateway), "plain_replies": len(plain_replies)}
    summary.update({k: report.get(k, 0) for k in (
        "steps_matched", "steps_corrected", "steps_dropped", "gateway_calls_added",
        "user_messages_dropped", "scripted_placeholders", "scripted_user_replies")})
    return out, summary
