"""A local OpenAI-compatible chat-completions server for free, deterministic tests.

Judge policies (answer depends only on the prompt, so upstream and Harbor get the same answer
for the same judge prompt):

- "yesno":  "YES" or "NO"
- "faulty": like yesno, but some prompts get "" (judge_null) or "MAYBE" (judge_unparsed)
- "yes":    always "YES"
- "down":   HTTP 500 for every request (judge unavailable)
- "status:<code>[:<message>]": that HTTP status for every request (e.g. 401, 402)
- "stall:<seconds>": answer "YES", but only after sleeping (request-timeout tests)
- a callable: prompt -> reply; a reply of None is sent as `"content": null`

Model policy "model": a deterministic reply derived from the request's messages.

Every request body is recorded so tests can compare what two clients actually sent.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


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

            def do_GET(self):
                # Upstream batch_eval.py's judge preflight lists models; nothing else uses GET.
                payload = json.dumps({"object": "list", "data": [{"id": "mock", "object": "model"}]}).encode()
                self.send_response(200 if self.path.rstrip("/").endswith("/models") else 404)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                with mock._lock:
                    mock.requests.append(body)
                policy = mock.policy
                status = None
                if not self.path.endswith("/chat/completions") or policy == "down":
                    status, message = 500, "mock server error"
                elif isinstance(policy, str) and policy.startswith("status:"):
                    _, code, *rest = policy.split(":", 2)
                    status, message = int(code), (rest[0] if rest else f"mock error {code}")
                if status is not None:
                    error = json.dumps({"error": {"message": message, "type": "mock_error", "code": status}})
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(error.encode())
                    return
                messages = body.get("messages", [])
                prompt = messages[-1]["content"] if messages else ""
                if callable(policy):
                    content = policy(prompt)
                elif policy == "model":
                    content = model_answer(messages)
                elif policy.startswith("stall:"):
                    time.sleep(float(policy.split(":", 1)[1]))
                    content = "YES"
                else:
                    content = judge_answer(policy, prompt)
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
        self.server.daemon_threads = True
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
    import signal
    import sys

    policy, host, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
    log_path = sys.argv[4] if len(sys.argv) > 4 else None  # request bodies, written on SIGTERM
    with MockOpenAI(policy, host, port) as server:

        def stop(*_):
            if log_path:
                with server._lock:
                    Path(log_path).write_text(
                        "\n".join(json.dumps(r, ensure_ascii=False) for r in server.requests)
                    )
            sys.exit(0)

        signal.signal(signal.SIGTERM, stop)
        print(f"mock {policy} server at {server.base_url}", flush=True)
        server.thread.join()
