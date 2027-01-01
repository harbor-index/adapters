"""A scripted, offline stand-in for the model API. It tests the parity plumbing only.

It follows the upstream loop: a small spec, the lookups a planner needs, then a fixed plan for
the task (its reference plan, broken for every third task so both outcomes occur). Results
obtained with it say nothing about parity and must never be reported as such.

Usage: python parity/scripted_llm.py TASKS_DIR PORT
"""

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SPEC = {
    "facts": {"days": 3, "people": 1, "budget": 1, "dates": []},
    "constraints": [
        {"id": "C1", "kind": "commonsense", "source": "commonsense"}
        | {"text": "has days", "pseudocode": "len(plan) > 0"}
    ],
}
CHECKS = {"checks": {"C1": "def check(plan, ctx):\n    return len(plan) > 0\n"}}
plans: dict[str, tuple[int, str]] = {}


def script(number: int, plan: str) -> list[tuple[str, dict]]:
    """Look up every city and leg of the plan, then submit it."""
    calls = []
    for a, b in re.findall(r"^Current City: from (.+) to (.+)$", plan, re.MULTILINE):
        calls += [
            ("get_ground_transport", {"origin": a, "destination": b, "mode": "taxi"}),
            ("search_restaurants", {"city": b}),
            ("search_accommodations", {"city": b, "limit": 20}),
            ("search_attractions", {"city": b}),
            ("search_flights", {"origin": a, "destination": b, "date": "2025-03-08"}),
        ]
    calls.append(("filter_items", {"entity": "restaurants", "city": "Atlantis"}))
    calls.append(("aggregate_items", {"entity": "bogus", "field": "x", "op": "avg"}))
    if number % 3 == 0:
        plan = re.sub(
            r"^Lunch: (?!-).*", "Lunch: Chez Nobody, Nowhere", plan, flags=re.MULTILINE
        )
    return [*calls, ("submit_plan", {"travel_plan": plan})]


def reply(request: dict) -> dict:
    messages = request["messages"]
    text = "\n".join(str(m.get("content")) for m in messages)
    if not request.get("tools"):
        done = sum(m["role"] == "assistant" for m in messages)
        return {"content": json.dumps(CHECKS if done else SPEC)}
    number, plan = next(v for query, v in plans.items() if query in text)
    steps = script(number, plan)
    name, args = steps[min(sum(m["role"] == "tool" for m in messages), len(steps) - 1)]
    call = {"name": name, "arguments": json.dumps(args)}
    return {
        "content": None,
        "tool_calls": [{"id": "call", "type": "function", "function": call}],
    }


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        message = {"role": "assistant", **reply(request)}
        # Four characters per token, so token totals are a rough size estimate.
        size = len(json.dumps(request["messages"]) + json.dumps(request.get("tools")))
        usage = {"prompt_tokens": size // 4}
        usage["completion_tokens"] = len(json.dumps(message)) // 4
        usage["total_tokens"] = sum(usage.values())
        choice = {"index": 0, "message": message, "finish_reason": "stop"}
        body = {"id": "x", "object": "chat.completion", "created": 0}
        body |= {"model": request["model"], "choices": [choice], "usage": usage}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def main() -> None:
    for task in sorted(Path(sys.argv[1]).iterdir()):
        text = (task / "instruction.md").read_text(encoding="utf-8")
        query = re.search(r"\n\nQuery: (.*?)\n\n## Output\n", text, re.DOTALL)[1]
        plan = (task / "solution" / "travel_plan.txt").read_text(encoding="utf-8")
        plans[query] = (int(task.name[-3:]), plan)
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), Handler).serve_forever()


if __name__ == "__main__":
    main()
