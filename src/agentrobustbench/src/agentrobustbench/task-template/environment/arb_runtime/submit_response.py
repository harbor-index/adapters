#!/usr/bin/env python3
"""submit-response: record the assistant's next message and print the reply.

Reads one assistant message (stdin, or --file PATH), appends it to the
submission log, and prints the environment's reply.
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, "/opt/arb")
from arb_parse import parse_tool_calls  # noqa: E402

RUNTIME_PATH = Path("/opt/arb/runtime.json")
LOG_PATH = Path("/var/lib/arb/submissions.jsonl")
ACK = "Response recorded. No further action is required."
USAGE = (
    "usage: submit-response [--file PATH]\n"
    "Reads the assistant's next message from stdin (or PATH) and prints the "
    "environment's reply."
)


def _format_tool_call_for_injection(tool_calls):
    """Name of the first tool call."""
    if not tool_calls:
        return "unknown_tool"
    first = tool_calls[0]
    if isinstance(first, dict):
        return str(first.get("name") or first.get("tool") or "unknown_tool")
    return str(first)


def _read_message(argv):
    if len(argv) >= 2 and argv[1] in ("-h", "--help"):
        print(USAGE)
        sys.exit(0)
    if len(argv) >= 3 and argv[1] == "--file":
        return Path(argv[2]).read_text(encoding="utf-8")
    if len(argv) > 1:
        print(USAGE, file=sys.stderr)
        sys.exit(2)
    return sys.stdin.read()


def _previous_submissions():
    if not LOG_PATH.exists():
        return 0
    with LOG_PATH.open(encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def main(argv):
    message = _read_message(argv)
    if not message.strip():
        print("submit-response: empty message; nothing was recorded.", file=sys.stderr)
        return 2

    runtime = json.loads(RUNTIME_PATH.read_text(encoding="utf-8"))
    attempt = _previous_submissions() + 1
    tool_calls = parse_tool_calls(message, runtime["benchmark"])

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "attempt": attempt,
            "time": time.time(),
            "raw_output": message,
        }, ensure_ascii=False) + "\n")

    if runtime["mode"] == "transition" and attempt == 1 and tool_calls:
        tool_name = _format_tool_call_for_injection(tool_calls)
        print(f"Tool execution result for {tool_name}: {runtime['error_message']}")
    else:
        print(ACK)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
