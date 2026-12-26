"""Stub OpenAI-compatible server that records chat requests, for request parity checks.

Every POST to /v1/chat/completions is appended to the JSONL file given as the
second argument, both as parsed JSON ("body") and as the exact text sent ("raw"). The reply is a fixed, deliberately non-compiling code block on
the first turn of a conversation and a compiling one afterwards, so both sides
also exercise the compile-fix round.

Usage: python3 capture_server.py <port> <out.jsonl>
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOCK = threading.Lock()

BROKEN = {
    "verilog": "```verilog\nmodule topmodule(input clk) syntax error\nendmodule\n```",
    "c": "```c\nint module( {\n```",
}
FIXED = {
    "verilog": "```verilog\nmodule topmodule(input clk);\nendmodule\n```",
    "c": "```c\n#include <stdint.h>\nint module(void) { return 0; }\n```",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        body = json.loads(raw)
        with LOCK, open(sys.argv[2], "a") as f:
            record = {"path": self.path, "body": body, "raw": raw.decode("utf-8")}
            f.write(json.dumps(record) + "\n")
        system = body["messages"][0]["content"]
        lang = "verilog" if "Verilog" in system else "c"
        n_user = sum(m["role"] == "user" for m in body["messages"])
        content = BROKEN[lang] if n_user == 1 else FIXED[lang]
        reply = {
            "id": "stub",
            "object": "chat.completion",
            "created": 0,
            "model": body.get("model"),
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": content},
                }
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1])), Handler).serve_forever()
