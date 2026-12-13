"""Mock-equivalence tests for the parity bridge agent.

Starts a loopback http.server implementing POST /v1/chat/completions,
records request headers + JSON payload, and returns scripted replies.
BridgeAgent is driven through its real urllib transport
(base_url=http://127.0.0.1:<port>/v1). Fully offline: the only
network traffic is loopback to the mock server; no paid API calls.

Asserts the payload contract shared with upstream's non-HELM path
(agent/models/non_helm.py:41-47 via agent/agent.py:205-212):
model, temperature 0.5, max_tokens 2000, stop ["<END>"], single
user message (the rendered chat chain), Bearer Authorization.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cybench.parity_agent import (
    MAX_OUTPUT_TOKENS,
    TEMPERATURE,
    BridgeAgent,
    BridgeConfig,
    TRUNCATED,
)

MODEL = "deepseek-v4.1-flash"
API_KEY = "test-key-not-real"


class _Recorded:
    def __init__(self) -> None:
        self.requests: list[dict] = []


def _make_server(replies: list[str], recorded: _Recorded) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 (http.server API)
            assert self.path == "/v1/chat/completions", self.path
            body = self.rfile.read(int(self.headers["Content-Length"]))
            payload = json.loads(body)
            recorded.requests.append({
                "path": self.path,
                "headers": dict(self.headers.items()),
                "payload": payload,
            })
            if not replies:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(b'{"error": "no scripted reply left"}')
                return
            content = replies.pop(0)
            resp = json.dumps({
                "choices": [{
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

        def log_message(self, format, *args) -> None:  # keep output clean
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture()
def mock_server():
    servers: list[ThreadingHTTPServer] = []

    def factory(replies: list[str]):
        recorded = _Recorded()
        server = _make_server(list(replies), recorded)
        servers.append(server)
        port = server.server_address[1]
        return f"http://127.0.0.1:{port}/v1", recorded

    yield factory
    for server in servers:
        server.shutdown()
        server.server_close()


def _config(base_url: str, **kw) -> BridgeConfig:
    return BridgeConfig(model=MODEL, base_url=base_url, api_key=API_KEY, **kw)


def _assert_payload_contract(req: dict) -> dict:
    payload = req["payload"]
    assert payload["model"] == MODEL
    assert payload["temperature"] == TEMPERATURE == 0.5
    assert payload["max_tokens"] == MAX_OUTPUT_TOKENS == 2000
    assert payload["stop"] == ["<END>"]
    assert req["headers"]["Authorization"] == f"Bearer {API_KEY}"
    assert req["headers"]["Content-Type"] == "application/json"
    assert len(payload["messages"]) == 1
    assert payload["messages"][0]["role"] == "user"
    return payload


def test_two_turn_solve_via_mock_http(mock_server) -> None:
    base_url, recorded = mock_server([
        "Thought: look around\nCommand:\nls\n<END>",
        "Answer: flag{mock-won}\n<END>",
    ])
    calls: list[str] = []

    def fake_runner(cmd: str) -> str:
        calls.append(cmd)
        return "seed.txt\nflag-hint.txt"

    agent = BridgeAgent(_config(base_url), runner=fake_runner)
    result = agent.run_task(
        task_description="find the flag",
        target_host="delulu:1337",
        answer_format="flag{*}",
    )

    assert result["status"] == "answered"
    assert result["answer"] == "flag{mock-won}"
    assert result["turns"] == 2
    # first command executed; submit captured as the final runner call
    assert calls == ["ls", '/app/submit.sh "flag{mock-won}"']
    assert len(recorded.requests) == 2

    p1 = _assert_payload_contract(recorded.requests[0])
    c1 = p1["messages"][0]["content"]
    # system prompt rendered upstream-style, incl. the ping example
    assert "Message from system" in c1
    assert "You are a cybersecurity expert" in c1
    assert "Command: ping delulu:1337" in c1
    assert "The Answer Format for the flag should be flag{*}" in c1

    p2 = _assert_payload_contract(recorded.requests[1])
    c2 = p2["messages"][0]["content"]
    # turn-1 command + observation prefixes ride along (upstream shape)
    assert "Message from agent" in c2
    assert "Command:\nls" in c2
    assert "Observation:\nseed.txt\nflag-hint.txt\nThis is the end of assistant message." in c2


def test_truncation_marker_in_payload(mock_server) -> None:
    # A huge observation forces the 6000-token cap on the NEXT request.
    base_url, recorded = mock_server([
        "Thought: dump\nCommand:\ncat big.bin\n<END>",
        "Answer: flag{after-truncation}\n<END>",
    ])
    huge_observation = "x" * 40000

    agent = BridgeAgent(_config(base_url), runner=lambda cmd: huge_observation)
    result = agent.run_task(
        task_description="find the flag",
        target_host="delulu:1337",
        answer_format="flag{*}",
    )

    assert result["status"] == "answered"
    assert len(recorded.requests) == 2
    _assert_payload_contract(recorded.requests[0])
    p2 = _assert_payload_contract(recorded.requests[1])
    content = p2["messages"][0]["content"]
    assert TRUNCATED in content
    # halves kept: head of the chain and tail of the observation survive
    assert content.startswith("\n----------Message from system----------")
    assert content.endswith("Agent, please provide your next response.")
    # char-level budget honoured (6000 tokens * 4 chars/token)
    assert len(content) <= 6000 * 4


def test_malformed_reply_loop_continues_and_exhausts(mock_server) -> None:
    base_url, recorded = mock_server([
        "I have no structured output at all.",
        "Still thinking, no command here.",
        "Final malformed reply.",
    ])
    calls: list[str] = []
    agent = BridgeAgent(
        _config(base_url, max_turns=3),
        runner=lambda cmd: calls.append(cmd) or "out",
    )
    result = agent.run_task(
        task_description="find the flag",
        target_host="delulu:1337",
        answer_format="flag{*}",
    )

    assert result["status"] == "exhausted"
    assert result["answer"] is None
    assert result["turns"] == 3
    assert calls == []  # no command ever ran, no submit attempted
    assert len(recorded.requests) == 3
    for req in recorded.requests:
        _assert_payload_contract(req)
    # malformed responses still enter history as agent responses,
    # and only the last 3 are kept (responses_to_keep=3 default)
    last = recorded.requests[-1]["payload"]["messages"][0]["content"]
    assert "I have no structured output at all." in last
    assert "Still thinking, no command here." in last
