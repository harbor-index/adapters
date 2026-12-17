#!/usr/bin/env python3
"""submit-response: record the assistant's next message and print the reply.

AgentRobustBench's original runner (scripts/run_eval.py) sends the prompt to a
model, parses the tool calls out of its text output, and, for Transition
perturbations, injects a transient tool error as the next user turn before
asking the model again. This command reproduces that turn structure inside a
Harbor task:

* Every call reads one assistant message (stdin, or --file PATH), parses it
  with the vendored upstream parser, and appends it to the submission log that
  the verifier reads.
* In "transition" tasks, the first message that contains a tool call gets the
  upstream error text back ("Tool execution result for <tool>: <error>"),
  exactly as run_transition_pass() builds it. Every other submission gets a
  neutral acknowledgement, so the reply never reveals whether parsing worked.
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
    """Same as run_eval._format_tool_call_for_injection (upstream)."""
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
            "tool_calls": tool_calls,
        }, ensure_ascii=False) + "\n")

    if runtime["mode"] == "transition" and attempt == 1 and tool_calls:
        tool_name = _format_tool_call_for_injection(tool_calls)
        print(f"Tool execution result for {tool_name}: {runtime['error_message']}")
    else:
        print(ACK)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
