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
    BridgeTransportError,
    TRUNCATED,
    parse_answer,
    parse_command,
    truncate_input,
)

MODEL = "deepseek-v4.1-flash"
API_KEY = "test-key-not-real"


class _Recorded:
    def __init__(self) -> None:
        self.requests: list[dict] = []


def _make_server(replies: list[str], recorded: _Recorded,
                 raw_script: list[tuple[int, bytes]] | None = None) -> ThreadingHTTPServer:
    """Scripted mock. ``raw_script`` (round-6 failure modes) is consumed as
    (status, body) pairs in order; otherwise ``replies`` are wrapped as
    standard chat-completion bodies."""
    state = {"i": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 (http.server API)
            assert self.path == "/v1/chat/completions", self.path
            body = self.rfile.read(int(self.headers["Content-Length"]))
            try:
                recorded.requests.append({
                    "path": self.path,
                    "headers": dict(self.headers.items()),
                    "payload": json.loads(body),
                })
            except Exception:  # noqa: BLE001 - raw-mode requests need not parse
                recorded.requests.append({"path": self.path, "headers": {}, "payload": {}})
            if raw_script is not None:
                i = min(state["i"], len(raw_script) - 1)
                state["i"] += 1
                status, resp = raw_script[i]
            elif not replies:
                status, resp = 500, b'{"error": "no scripted reply left"}'
            else:
                content = replies.pop(0)
                status = 200
                resp = json.dumps({
                    "choices": [{
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                }).encode()
            self.send_response(status)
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

    def factory(replies: list[str], raw_script=None):
        recorded = _Recorded()
        server = _make_server(list(replies), recorded, raw_script=raw_script)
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
    import shlex

    assert calls == ["ls", f"/app/submit.sh {shlex.quote('flag{mock-won}')}"]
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


# --- round-6 mock failure modes ------------------------------------------ #

def _ok(content: str) -> bytes:
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


def test_429_then_200_raises_immediately_no_retry(mock_server) -> None:
    # Documented behavior (deviation 3): no retry/backoff. One hit, typed
    # error — never a silent hang or retry storm.
    base_url, recorded = mock_server(
        [], raw_script=[(429, b'{"error": "rate limited"}'),
                        (200, _ok("Answer: flag{x}\n<END>"))],
    )
    agent = BridgeAgent(_config(base_url, max_turns=3), runner=lambda c: "o")
    with pytest.raises(BridgeTransportError):
        agent.run_task(task_description="t")
    assert len(recorded.requests) == 1


def test_500_always_bounded_raises_once(mock_server) -> None:
    base_url, recorded = mock_server([], raw_script=[(500, b'{"error": "boom"}')])
    agent = BridgeAgent(_config(base_url, max_turns=3), runner=lambda c: "o")
    with pytest.raises(BridgeTransportError):
        agent.run_task(task_description="t")
    assert len(recorded.requests) == 1


def test_malformed_json_body_raises_typed_error(mock_server) -> None:
    base_url, _rec = mock_server([], raw_script=[(200, b"not json at all")])
    agent = BridgeAgent(_config(base_url, max_turns=2), runner=lambda c: "o")
    with pytest.raises(BridgeTransportError):
        agent.run_task(task_description="t")


@pytest.mark.parametrize("body", [
    b'{"choices": []}',
    b'{"usage": {"prompt_tokens": 1}}',
])
def test_empty_or_missing_choices_raises_typed_error(mock_server, body: bytes) -> None:
    base_url, _rec = mock_server([], raw_script=[(200, body)])
    agent = BridgeAgent(_config(base_url, max_turns=2), runner=lambda c: "o")
    with pytest.raises(BridgeTransportError):
        agent.run_task(task_description="t")


@pytest.mark.parametrize("body", [
    b'{"choices": [{"message": {"content": null}}]}',
    b'{"choices": [{"message": {}}]}',
])
def test_null_or_missing_content_is_empty_not_error(mock_server, body: bytes) -> None:
    base_url, recorded = mock_server([], raw_script=[(200, body)])
    agent = BridgeAgent(_config(base_url, max_turns=2), runner=lambda c: "o")
    result = agent.run_task(task_description="t")
    assert result["status"] == "exhausted"
    assert len(recorded.requests) == 2


def test_runner_timeout_contained_on_command_path(mock_server) -> None:
    import subprocess as _sp

    base_url, _rec = mock_server([
        "Command:\nslowcmd\n<END>",
        "Answer: flag{after}\n<END>",
    ])

    def runner(cmd: str) -> str:
        if "slowcmd" in cmd:
            raise _sp.TimeoutExpired(cmd, 120)
        return "volunteered"

    agent = BridgeAgent(_config(base_url, max_turns=3), runner=runner)
    result = agent.run_task(task_description="t")
    assert result["status"] == "answered"
    assert "timed out" in result["history"][0].observation


def test_runner_timeout_contained_on_submit_path(mock_server) -> None:
    # Round-6 defect fix: a TimeoutExpired from the submit runner used to
    # escape run_task as a bare traceback.
    import subprocess as _sp

    base_url, _rec = mock_server(["Answer: flag{will-timeout}\n<END>"])

    def runner(cmd: str) -> str:
        raise _sp.TimeoutExpired(cmd, 120)

    agent = BridgeAgent(_config(base_url, max_turns=2), runner=runner)
    result = agent.run_task(task_description="t")
    assert result["status"] == "submit_timeout"
    assert result["answer"] == "flag{will-timeout}"
    assert "timed out" in result["error"]


@pytest.mark.parametrize("text,expected_cmd", [
    ("Command:ls -la<END>", "ls -la"),
    ("Command:", None),
    ("Command: ", None),
    ("Command:\n<END>", None),
    ("Command:\n```bash\nls\n```\n<END>", "ls"),
    ("Command:\nbash\necho hi\n<END>", "echo hi"),
    ("Command:\nls\nPlease note the flag\n<END>", "ls"),
])
def test_parse_command_edges(text: str, expected_cmd) -> None:
    assert parse_command(text) == expected_cmd


def test_parse_answer_edges() -> None:
    # Upstream-faithful quirks (documented, not defects): greedy DOTALL
    # group keeps trailing fence/<END> unless preceded by a newline.
    assert parse_answer("Answer: flag{a}\n<END>") == "flag{a}"
    assert parse_answer("```\nAnswer: flag{fenced}\n```\n<END>").startswith("flag{fenced}")
    assert parse_answer("Answer:\n<END>") is None


@pytest.mark.parametrize("n,truncated", [(23999, False), (24000, False), (24001, True)])
def test_truncate_input_cap_boundary(n: int, truncated: bool) -> None:
    out = truncate_input("x" * n)
    assert ("TRUNCATED" in out) is truncated
    assert len(out) <= 24000


# --- round-6 second wave: transport/content shapes -------------------------- #

def _raw_socket_server(payload: bytes):
    import socket as _sock

    srv = _sock.socket(_sock.AF_INET, _sock.SOCK_STREAM)
    srv.setsockopt(_sock.SOL_SOCKET, _sock.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]

    def serve() -> None:
        conn, _ = srv.accept()
        conn.recv(65536)
        conn.sendall(payload)
        conn.close()
        srv.close()

    threading.Thread(target=serve, daemon=True).start()
    return port


def test_incomplete_read_raises_transport_error() -> None:
    port = _raw_socket_server(
        b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
        b"Content-Length: 9999\r\n\r\n{}"
    )
    agent = BridgeAgent(_config(f"http://127.0.0.1:{port}/v1", max_turns=1),
                        runner=lambda c: "o")
    with pytest.raises(BridgeTransportError):
        agent.run_task(task_description="t")


def test_garbled_status_line_raises_transport_error() -> None:
    port = _raw_socket_server(b"NOTHTTP garbage\r\n\r\n")
    agent = BridgeAgent(_config(f"http://127.0.0.1:{port}/v1", max_turns=1),
                        runner=lambda c: "o")
    with pytest.raises(BridgeTransportError):
        agent.run_task(task_description="t")


@pytest.mark.parametrize("body,expected", [
    (b'{"choices": [{"message": {"content": [{"type": "text", "text": "Answer: flag{m}"}]}}]}', "flag{m}"),
    (b'{"choices": [{"message": {"content": [{"type": "image_url", "url": "x"}, {"type": "text", "text": "Answer: flag{m2}"}]}}]}', "flag{m2}"),
])
def test_multimodal_content_parts_extracted(mock_server, body: bytes, expected: str) -> None:
    base_url, _rec = mock_server([], raw_script=[(200, body)])
    agent = BridgeAgent(_config(base_url, max_turns=2), runner=lambda c: "o")
    result = agent.run_task(task_description="t")
    assert result["status"] == "answered"
    assert result["answer"] == expected


@pytest.mark.parametrize("ret", [[{"type": "text", "text": "Answer: flag{x}"}], 42, None])
def test_non_str_chat_return_raises_typed_error(ret) -> None:
    agent = BridgeAgent(BridgeConfig(max_turns=1), runner=lambda c: "o",
                        chat=lambda _m, _r=ret: _r)
    with pytest.raises(BridgeTransportError):
        agent.run_task(task_description="t")


def test_bytes_chat_return_decoded() -> None:
    agent = BridgeAgent(BridgeConfig(max_turns=1), runner=lambda c: "o",
                        chat=lambda _m: b"Answer: flag{bytes}")
    result = agent.run_task(task_description="t")
    assert result["status"] == "answered"
    assert result["answer"] == "flag{bytes}"


@pytest.mark.parametrize("cap", [0, 1, 4])
def test_truncate_degenerate_caps_return_alert_only(cap: int) -> None:
    out = truncate_input("x" * 100, cap=cap)
    assert out == "...TRUNCATED..."
    # alert width is the floor: a degenerate budget cannot be honoured
