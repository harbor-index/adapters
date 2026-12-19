"""GPT-6.2 Sol controller for the native and Harbor robot interfaces.

The public motor tools and robot instructions in tools.json are derived from
FudanCVL/RoboEscape (Apache-2.0), revision 3dd809206a3cfd6d7e3f17fd32c1028b47d52246.
The developer text describes the offline shell used on both sides.
"""

import base64
import hashlib
import json
import time
from pathlib import Path

from .budget import MODEL, call

VERSION = "0.1.0"
_PUBLIC = json.loads(Path(__file__).with_name("tools.json").read_text(encoding="utf8"))
SCHEMAS = _PUBLIC["tools"]
ROBOT = {item["name"] for item in SCHEMAS if item["name"] != "shell"}


def motor_task(budget):
    template = Path(__file__).parent / "task-template" / "instruction.md"
    return template.read_bytes().decode().replace("__BUDGET__", str(budget))


def packet(tool, params):
    if tool not in ROBOT | {"shell"} or not isinstance(params, dict):
        raise ValueError("Unknown tool")
    return {"tool": tool, "arguments": params}


def tool_result(reply):
    value = reply.copy()
    data = value.pop("image", None)
    value.pop("escaped", None)
    result = [{"type": "input_text", "text": json.dumps(value)}]
    if data:
        if value["camera_order"] != ["left", "right", "wrist"]:
            raise ValueError("camera order")
        if not base64.b64decode(data, validate=True).startswith(b"\xff\xd8"):
            raise ValueError("camera jpeg")
        result.extend(
            [
                {
                    "type": "input_text",
                    "text": "camera views, left to right: left, right, wrist",
                },
                {"type": "input_image", "image_url": "data:image/jpeg;base64," + data},
            ]
        )
    return result


def drive(trial, task, budget, transact, folder, request=call):
    if task != motor_task(budget):
        raise RuntimeError("Upstream prompt mismatch")
    prefix = [
        {"role": "developer", "content": _PUBLIC["instructions"]},
        {"role": "user", "content": task},
    ]
    protocol = {
        "model": MODEL,
        "agent_version": VERSION,
        "reasoning": "medium",
        "prompt": prefix,
        "tools": SCHEMAS,
        "budget": budget,
        "history": "Retain complete pairs, drop oldest pairs above 60k input until the latest 12 remain",
    }
    (folder / "protocol.json").write_text(
        json.dumps(protocol, indent=2), encoding="utf8"
    )
    turns = []
    used = shell = 0
    with (folder / "trace.jsonl").open("x", encoding="utf8") as trace:

        def log(**d):
            trace.write(json.dumps(d, ensure_ascii=False) + "\n")
            trace.flush()

        def finish(reason):
            transact(packet("finish", {}))
            log(tool="finish", termination=reason)
            return used + 1, shell

        while used < budget - 1:
            history = prefix + [item for pair in turns for item in pair]
            resp = request(trial, history, SCHEMAS)
            usage = resp["usage"]
            output = resp["output"]
            fn = [x for x in output if x["type"] == "function_call"]
            log(time=time.time(), id=resp["id"], model=resp["model"], usage=usage)
            if not fn:
                return finish("turn_end")
            if len(fn) != 1:
                raise RuntimeError("Parallel responses not supported")
            f = fn[0]
            name, params = f["name"], json.loads(f["arguments"])
            cmd = packet(name, params)
            reply = transact(cmd)
            if name == "shell":
                shell += 1
            else:
                used += 1
            log(
                tool=name,
                arguments=params,
                robot_calls=used,
                shell_calls=shell,
                observation_digest=hashlib.sha256(
                    json.dumps(reply, sort_keys=True).encode()
                ).hexdigest(),
            )
            if name == "finish":
                return used, shell
            parts = tool_result(reply)
            if name != "shell" and "image" in reply:
                (folder / f"{used:04d}.jpg").write_bytes(
                    base64.b64decode(reply["image"])
                )
            turns.append(
                output
                + [
                    {
                        "type": "function_call_output",
                        "call_id": f["call_id"],
                        "output": parts,
                    }
                ]
            )
            if usage["input_tokens"] > 60000 and len(turns) > 12:
                turns = turns[-12:]
                log(truncated=True)
        return finish("tool_budget")
