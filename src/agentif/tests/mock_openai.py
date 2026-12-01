"""A local OpenAI-compatible chat-completions server for free, deterministic tests.

Judge policies (answer depends only on the prompt, so upstream and Harbor get the same answer
for the same judge prompt):

- "yesno":  "YES" or "NO"
- "faulty": like yesno, but some prompts get "" (judge_null) or "MAYBE" (judge_unparsed)
- "yes":    always "YES"
- "down":   HTTP 500 for every request (judge unavailable)

Model policy "model": a deterministic reply derived from the request's messages.

Every request body is recorded so tests can compare what two clients actually sent.
"""

from __future__ import annotations

import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def prompt_hash(text: str) -> int:
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)


def judge_answer(policy: str, prompt: str) -> str:
    if policy == "yes":
        return "YES"
    h = prompt_hash(prompt)
    if policy == "faulty":
        if h % 11 == 0:
            return ""
        if h % 13 == 0:
            return "MAYBE"
    return "NO" if h % 3 == 0 else "YES"


def model_answer(messages: list[dict]) -> str:
    digest = hashlib.sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return f"mock reply {digest[:16]}"


class MockOpenAI:
    def __init__(self, policy: str = "yesno", host: str = "127.0.0.1", port: int = 0):
        self.policy = policy
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep test output quiet
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                with mock._lock:
                    mock.requests.append(body)
                if not self.path.endswith("/chat/completions") or mock.policy == "down":
                    self.send_response(500)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"error": {"message": "mock server error", "type": "server_error"}}')
                    return
                messages = body.get("messages", [])
                if mock.policy == "model":
                    content = model_answer(messages)
                else:
                    content = judge_answer(mock.policy, messages[-1]["content"] if messages else "")
                payload = {
                    "id": "chatcmpl-mock",
                    "object": "chat.completion",
                    "created": 0,
                    "model": body.get("model", "mock"),
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
                data = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer((host, port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}/v1"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    # Standalone use for Harbor end-to-end checks: python tests/mock_openai.py yesno 0.0.0.0 18080
    import sys

    policy, host, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
    with MockOpenAI(policy, host, port) as server:
        print(f"mock {policy} server at {server.base_url}", flush=True)
        server.thread.join()
