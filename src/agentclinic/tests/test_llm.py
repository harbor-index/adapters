import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from agentclinic import llm


class FakeOpenAI:
    def __init__(self, replies):
        self.replies = list(replies)
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
                status, content = outer.replies.pop(0)
                ok = {
                    "usage": {"prompt_tokens": 10, "completion_tokens": 3},
                    "choices": [{"message": {"content": content}}],
                }
                payload = json.dumps(ok if status == 200 else {"error": content})
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(payload.encode())

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def fake():
    servers = []

    def make(replies):
        server = FakeOpenAI(replies)
        servers.append(server)
        return server

    yield make
    for server in servers:
        server.close()


def test_chat_sends_upstream_request_shape(fake):
    server = fake([(200, "I have  double\n vision.")])
    client = llm.ChatClient(base_url=server.url, api_key="sk-test", retry_sleep=0)
    assert client("gpt-4o-mini", "SYS", "USER") == "I have double vision."
    request = server.requests[0]
    assert request["path"] == "/v1/chat/completions"
    assert request["auth"] == "Bearer sk-test"
    assert request["body"] == {
        "model": "gpt-4o-mini",
        "messages": [{"role": "system", "content": "SYS"}, {"role": "user", "content": "USER"}],
        "temperature": 0.05,
        "max_tokens": 200,
    }


def test_chat_retries_then_succeeds(fake):
    server = fake([(503, "busy"), (429, "slow down"), (200, "Yes")])
    client = llm.ChatClient(base_url=server.url, api_key="k", tries=3, retry_sleep=0)
    assert client("m", "s", "u") == "Yes"
    assert len(server.requests) == 3


def test_chat_raises_after_tries(fake):
    server = fake([(500, "boom")] * 2)
    client = llm.ChatClient(base_url=server.url, api_key="k", tries=2, retry_sleep=0)
    with pytest.raises(llm.LLMError, match="2 attempts"):
        client("m", "s", "u")


def test_from_env(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://example.test/v1/")
    monkeypatch.setenv("AGENTCLINIC_LLM_TRIES", "4")
    monkeypatch.setenv("AGENTCLINIC_LLM_RETRY_SLEEP", "0.5")
    client = llm.ChatClient.from_env()
    assert (client.base_url, client.api_key, client.tries, client.retry_sleep) == (
        "https://example.test/v1",
        "sk-env",
        4,
        0.5,
    )


def test_from_env_defaults(monkeypatch):
    for name in ("OPENAI_BASE_URL", "AGENTCLINIC_LLM_TRIES", "AGENTCLINIC_LLM_RETRY_SLEEP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    client = llm.ChatClient.from_env()
    assert (client.base_url, client.tries, client.retry_sleep, client.deadline) == (
        "https://api.openai.com/v1",
        30,
        5.0,
        50.0,
    )


def test_from_env_requires_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(llm.LLMError, match="OPENAI_API_KEY"):
        llm.ChatClient.from_env()


def test_chat_retries_after_dropped_connection(monkeypatch):
    import http.client
    import io

    calls = []

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout):
        calls.append(1)
        if len(calls) == 1:
            raise http.client.RemoteDisconnected("Remote end closed connection without response")
        if len(calls) == 2:
            raise ConnectionResetError(54, "Connection reset by peer")
        return Response(json.dumps({"choices": [{"message": {"content": "Yes"}}]}).encode())

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    client = llm.ChatClient(base_url="http://x/v1", api_key="k", tries=3, retry_sleep=0)
    assert client("m", "s", "u") == "Yes"
    assert len(calls) == 3


def test_chat_gives_up_at_deadline(fake):
    server = fake([(503, "busy")] * 50)
    client = llm.ChatClient(base_url=server.url, api_key="k", tries=50, retry_sleep=0.05, deadline=0.2)
    with pytest.raises(llm.LLMError, match="deadline"):
        client("m", "s", "u")
    assert len(server.requests) < 50


def test_chat_null_content_is_retried_then_fails(fake):
    server = fake([(200, None), (200, None)])
    client = llm.ChatClient(base_url=server.url, api_key="k", tries=2, retry_sleep=0)
    with pytest.raises(llm.LLMError, match="2 attempts"):
        client("m", "s", "u")


def test_default_deadline_fits_inside_tool_timeouts():
    assert llm.DEFAULT_DEADLINE <= 50


def test_chat_records_served_model(monkeypatch):
    import io

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    body = {"model": "gpt-4o-mini-2024-07-18", "choices": [{"message": {"content": "Yes"}}]}
    monkeypatch.setattr(llm.urllib.request, "urlopen", lambda request, timeout: Response(json.dumps(body).encode()))
    client = llm.ChatClient(base_url="http://x/v1", api_key="k", retry_sleep=0)
    assert client.last_model is None
    client("gpt-4o-mini", "s", "u")
    assert client.last_model == "gpt-4o-mini-2024-07-18"


def test_chat_accumulates_usage(fake):
    server = fake([(200, "a"), (200, "b")])
    client = llm.ChatClient(base_url=server.url, api_key="k", retry_sleep=0)
    client("m", "s", "u")
    client("m", "s", "u")
    assert client.usage == {"prompt_tokens": 20, "completion_tokens": 6}


def test_chat_records_finish_reason(monkeypatch):
    import io

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    body = {"choices": [{"message": {"content": "Yes"}, "finish_reason": "stop"}], "usage": "malformed"}
    monkeypatch.setattr(llm.urllib.request, "urlopen", lambda request, timeout: Response(json.dumps(body).encode()))
    client = llm.ChatClient(base_url="http://x/v1", api_key="k", tries=1, retry_sleep=0)
    assert client("m", "s", "u") == "Yes"
    assert client.last_finish_reason == "stop"


def _scripted_urlopen(monkeypatch, bodies):
    import io

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    sent = []

    def urlopen(request, timeout):
        sent.append(request)
        return Response(json.dumps(bodies[len(sent) - 1]).encode())

    monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
    return sent


@pytest.mark.parametrize("finish_reason", ["length", "content_filter", "tool_calls"])
@pytest.mark.parametrize("content", [None, "Ye", ""])
def test_incomplete_reply_stops_without_retry_when_asked(monkeypatch, content, finish_reason):
    sent = _scripted_urlopen(
        monkeypatch,
        [
            {"choices": [{"message": {"content": content}, "finish_reason": finish_reason}]},
            {"choices": [{"message": {"content": "Yes"}, "finish_reason": "stop"}]},
        ],
    )
    client = llm.ChatClient(base_url="http://x/v1", api_key="k", tries=3, retry_sleep=0)
    client.stop_on_incomplete = True
    reply = client("m", "s", "u")
    assert len(sent) == 1 and client.last_finish_reason == finish_reason
    assert reply == (content or "")


def test_completed_reply_without_finish_reason_is_accepted_when_stopping_on_incomplete(monkeypatch):
    _scripted_urlopen(monkeypatch, [{"choices": [{"message": {"content": "Yes"}}]}])
    client = llm.ChatClient(base_url="http://x/v1", api_key="k", tries=1, retry_sleep=0)
    client.stop_on_incomplete = True
    assert client("m", "s", "u") == "Yes" and client.last_finish_reason is None


def test_truncated_reply_is_accepted_by_default_as_upstream(monkeypatch):
    _scripted_urlopen(monkeypatch, [{"choices": [{"message": {"content": "Ye"}, "finish_reason": "length"}]}])
    client = llm.ChatClient(base_url="http://x/v1", api_key="k", tries=1, retry_sleep=0)
    assert client.stop_on_incomplete is False
    assert client("m", "s", "u") == "Ye" and client.last_finish_reason == "length"


def _judge_client():
    client = llm.ChatClient(base_url="http://x/v1", api_key="k", tries=3, retry_sleep=0)
    client.stop_on_incomplete = True
    return client


@pytest.mark.parametrize(
    "choice",
    [
        {"message": {"content": "Yes"}, "finish_reason": None},
        {"message": {"content": 7}, "finish_reason": "length"},
        {"message": {"content": ["Yes"]}, "finish_reason": "stop"},
        {"message": {"content": None}, "finish_reason": "stop"},
        {"message": None, "finish_reason": "stop"},
    ],
)
def test_judge_mode_classifies_before_parsing_and_never_retries(monkeypatch, choice):
    sent = _scripted_urlopen(
        monkeypatch, [{"choices": [choice]}, {"choices": [{"message": {"content": "Yes"}, "finish_reason": "stop"}]}]
    )
    client = _judge_client()
    reply = client("m", "s", "u")
    assert len(sent) == 1 and client.last_incomplete is True
    assert reply == ("Yes" if choice.get("message") and choice["message"].get("content") == "Yes" else "")


def test_judge_mode_completed_reply_is_not_incomplete(monkeypatch):
    _scripted_urlopen(monkeypatch, [{"choices": [{"message": {"content": "Yes"}, "finish_reason": "stop"}]}])
    client = _judge_client()
    assert client("m", "s", "u") == "Yes" and client.last_incomplete is False


def test_simulator_mode_accepts_truncated_text_as_upstream(monkeypatch):
    _scripted_urlopen(
        monkeypatch, [{"choices": [{"message": {"content": "RESULTS: long"}, "finish_reason": "length"}]}]
    )
    client = _judge_client()
    client.complete_reasons = ("stop", "length")
    assert client("m", "s", "u") == "RESULTS: long" and client.last_incomplete is False


def _http_error_urlopen(monkeypatch, codes):
    import io

    sent = []

    def urlopen(request, timeout):
        sent.append(request)
        code = codes[min(len(sent) - 1, len(codes) - 1)]
        raise llm.urllib.error.HTTPError(
            request.full_url, code, "error", {}, io.BytesIO(b'{"error": {"code": "context_length_exceeded"}}')
        )

    monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
    return sent


@pytest.mark.parametrize("code", [400, 413, 422])
def test_request_rejection_is_not_retried_when_classifying(monkeypatch, code):
    sent = _http_error_urlopen(monkeypatch, [code])
    client = _judge_client()
    with pytest.raises(llm.LLMConfigurationError):
        client("m", "s", "u")
    assert len(sent) == 2
    sent = _scripted_http(monkeypatch, [("http", (code, {"code": "context_length_exceeded"})), ("ok", "OK")])
    with pytest.raises(llm.LLMRequestRejected) as caught:
        _judge_client()("m", "s", "u")
    assert len(sent) == 2 and caught.value.status == code and caught.value.request_rejected is True


@pytest.mark.parametrize("code", [401, 403, 429, 500, 503])
def test_other_http_errors_are_retried_outages(monkeypatch, code):
    sent = _http_error_urlopen(monkeypatch, [code])
    client = _judge_client()
    with pytest.raises(llm.LLMError) as caught:
        client("m", "s", "u")
    assert len(sent) == 3 and not isinstance(caught.value, llm.LLMRequestRejected)


def test_default_client_retries_request_rejections_as_upstream(monkeypatch):
    sent = _http_error_urlopen(monkeypatch, [400])
    client = llm.ChatClient(base_url="http://x/v1", api_key="k", tries=2, retry_sleep=0)
    with pytest.raises(llm.LLMError):
        client("m", "s", "u")
    assert len(sent) == 2


def _scripted_http(monkeypatch, responses, delays=None, timeouts=None):
    import io
    import socket
    import time as clock

    sent = []

    class Response(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def urlopen(request, timeout):
        sent.append(json.loads(request.data))
        if timeouts is not None:
            timeouts.append(timeout)
        index = min(len(sent) - 1, len(responses) - 1)
        delay = (delays or {}).get(index, 0)
        if delay:
            if timeout < delay:
                clock.sleep(timeout)
                raise socket.timeout("timed out")
            clock.sleep(delay)
        kind, value = responses[index]
        if kind == "ok":
            body = {"model": "served", "choices": [{"message": {"content": value}, "finish_reason": "stop"}]}
            return Response(json.dumps(body).encode())
        if kind == "raw":
            return Response(value if isinstance(value, bytes) else json.dumps(value).encode())
        status, error = value
        payload = json.dumps({"error": error}).encode() if error is not None else b"bad request"
        raise llm.urllib.error.HTTPError(request.full_url, status, "error", {}, io.BytesIO(payload))

    monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
    return sent


@pytest.mark.parametrize(
    "code",
    [
        "context_length_exceeded",
        "string_above_max_length",
        "content_policy_violation",
        "content_filter",
        "invalid_prompt",
    ],
)
def test_known_input_rejection_codes_need_an_accepted_neutral_resend(monkeypatch, code):
    sent = _scripted_http(monkeypatch, [("http", (400, {"code": code, "message": "rejected"})), ("ok", "OK")])
    with pytest.raises(llm.LLMRequestRejected):
        _judge_client()("m", "s", "agent text")
    assert len(sent) == 2 and sent[1]["messages"][1]["content"] == llm.NEUTRAL_PROBE_TEXT


@pytest.mark.parametrize("code", ["content_filter", "context_length_exceeded", "invalid_prompt"])
def test_input_code_with_a_rejected_resend_is_a_configuration_failure(monkeypatch, code):
    error = {"code": code, "message": "rejected"}
    sent = _scripted_http(monkeypatch, [("http", (400, error)), ("http", (400, error))])
    with pytest.raises(llm.LLMConfigurationError):
        _judge_client()("m", "case data", "agent text")
    assert len(sent) == 2


@pytest.mark.parametrize(
    "body",
    [
        {"error": {"message": "upstream failure", "code": "server_error"}},
        {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}], "error": {"message": "partial"}},
        {"choices": []},
        {"object": "chat.completion"},
        b"not json",
        b"[1, 2]",
    ],
)
def test_neutral_resend_counts_only_as_a_well_formed_completion(monkeypatch, body):
    sent = _scripted_http(monkeypatch, [("http", (400, None)), ("raw", body)])
    with pytest.raises(llm.LLMConfigurationError):
        _judge_client()("m", "s", "agent text")
    assert len(sent) == 2


@pytest.mark.parametrize("code", [{"type": "filter"}, 7, ["content_filter"], True, 3.5])
def test_non_string_error_codes_are_unknown_codes(monkeypatch, code):
    error = {"code": code, "message": "rejected", "innererror": {"code": {"nested": 1}}}
    sent = _scripted_http(monkeypatch, [("http", (400, error)), ("ok", "OK")])
    with pytest.raises(llm.LLMRequestRejected):
        _judge_client()("m", "s", "agent text")
    assert len(sent) == 2
    sent = _scripted_http(monkeypatch, [("http", (400, error)), ("http", (400, error))])
    with pytest.raises(llm.LLMConfigurationError):
        _judge_client()("m", "s", "agent text")


@pytest.mark.parametrize(
    "param",
    [
        "model",
        "max_tokens",
        "max_completion_tokens",
        "temperature",
        "top_p",
        "n",
        "stop",
        "tools",
        "tool_choice",
        "response_format",
        "seed",
    ],
)
def test_input_code_naming_a_fixed_request_field_is_a_configuration_error(monkeypatch, param):
    error = {"code": "string_above_max_length", "param": param, "message": "too long"}
    sent = _scripted_http(monkeypatch, [("http", (400, error)), ("ok", "OK")])
    with pytest.raises(llm.LLMConfigurationError):
        _judge_client()("m", "s", "agent text")
    assert len(sent) == 1


@pytest.mark.parametrize(
    "param", ["messages", "messages[1].content", "messages.[1].content", "prompt", "input", "content"]
)
def test_input_code_naming_the_messages_goes_to_the_neutral_resend(monkeypatch, param):
    error = {"code": "string_above_max_length", "param": param, "message": "too long"}
    sent = _scripted_http(monkeypatch, [("http", (400, error)), ("ok", "OK")])
    with pytest.raises(llm.LLMRequestRejected):
        _judge_client()("m", "s", "agent text")
    assert len(sent) == 2


def test_neutral_resend_never_outlives_the_call_deadline(monkeypatch):
    import time as clock

    timeouts = []
    _scripted_http(monkeypatch, [("http", (400, None)), ("ok", "OK")], delays={1: 3.0}, timeouts=timeouts)
    client = llm.ChatClient(base_url="http://x/v1", api_key="k", tries=3, retry_sleep=0, deadline=0.5)
    client.stop_on_incomplete = True
    started = clock.monotonic()
    with pytest.raises(llm.LLMConfigurationError, match="timed out|failed"):
        client("m", "s", "agent text")
    assert clock.monotonic() - started < 1.0
    assert timeouts[1] <= 0.5


@pytest.mark.parametrize(
    "code", ["unsupported_parameter", "unsupported_value", "model_not_found", "invalid_api_key", "unknown_parameter"]
)
def test_known_configuration_codes_are_infrastructure_errors(monkeypatch, code):
    sent = _scripted_http(monkeypatch, [("http", (400, {"code": code, "message": "bad config"}))])
    with pytest.raises(llm.LLMError) as caught:
        _judge_client()("m", "s", "agent text")
    assert not isinstance(caught.value, llm.LLMRequestRejected)
    assert isinstance(caught.value, llm.LLMConfigurationError) and len(sent) == 1


@pytest.mark.parametrize("error", [None, {"message": "Bad request"}, {"code": "something_new", "message": "?"}])
@pytest.mark.parametrize("status", [400, 413, 422])
def test_unknown_rejection_is_agent_caused_when_a_neutral_resend_is_accepted(monkeypatch, error, status):
    sent = _scripted_http(monkeypatch, [("http", (status, error)), ("ok", "OK")])
    client = _judge_client()
    with pytest.raises(llm.LLMRequestRejected) as caught:
        client("m", "the system prompt", "agent text")
    assert len(sent) == 2 and "neutral" in str(caught.value)
    first, probe = sent
    assert probe["model"] == first["model"] and probe["temperature"] == first["temperature"]
    assert probe["max_tokens"] == first["max_tokens"] and probe["messages"][0] == first["messages"][0]
    assert probe["messages"][1]["content"] == llm.NEUTRAL_PROBE_TEXT != first["messages"][1]["content"]


@pytest.mark.parametrize("error", [None, {"message": "Bad request"}])
def test_unknown_rejection_is_a_configuration_failure_when_the_neutral_resend_is_rejected(monkeypatch, error):
    sent = _scripted_http(monkeypatch, [("http", (400, error)), ("http", (400, error))])
    with pytest.raises(llm.LLMConfigurationError):
        _judge_client()("m", "s", "agent text")
    assert len(sent) == 2


def test_azure_prompt_content_filter_with_an_accepted_resend_is_agent_caused(monkeypatch):
    azure = {
        "message": "The response was filtered due to the prompt triggering the content management policy.",
        "type": None,
        "param": "prompt",
        "code": "content_filter",
        "status": 400,
        "innererror": {"code": "ResponsibleAIPolicyViolation"},
    }
    sent = _scripted_http(monkeypatch, [("http", (400, azure)), ("ok", "OK")])
    with pytest.raises(llm.LLMRequestRejected):
        _judge_client()("m", "s", "agent text")
    assert len(sent) == 2


def test_neutral_resend_uses_the_callers_neutral_text(monkeypatch):
    sent = _scripted_http(monkeypatch, [("http", (400, None)), ("ok", "OK")])
    with pytest.raises(llm.LLMRequestRejected):
        _judge_client()("m", "s", "reference and agent text", probe_user="reference and neutral text")
    assert sent[1]["messages"] == [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "reference and neutral text"},
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"choices": [{}]},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"content": ""}}]},
        {"choices": [{"message": {"content": None}, "finish_reason": "stop"}]},
        {"choices": [{"message": {"content": ["OK"]}, "finish_reason": "stop"}]},
        {"choices": [None]},
    ],
)
def test_neutral_resend_needs_text_content(monkeypatch, body):
    sent = _scripted_http(monkeypatch, [("http", (400, None)), ("raw", body)])
    with pytest.raises(llm.LLMConfigurationError):
        _judge_client()("m", "s", "agent text")
    assert len(sent) == 2


def _trickling_urlopen(monkeypatch, total_seconds, steps=30):
    import io
    import time as clock

    calls = []

    class Trickle(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, *args):
            for _ in range(steps):
                clock.sleep(total_seconds / steps)
            body = {"model": "m", "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]}
            return json.dumps(body).encode()

    def urlopen(request, timeout):
        calls.append(timeout)
        if len(calls) == 1:
            raise llm.urllib.error.HTTPError(request.full_url, 400, "error", {}, io.BytesIO(b"bad request"))
        return Trickle()

    monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
    return calls


def test_trickling_neutral_resend_is_cut_at_the_call_deadline(monkeypatch):
    import time as clock

    _trickling_urlopen(monkeypatch, total_seconds=3.0)
    client = llm.ChatClient(base_url="http://x/v1", api_key="k", tries=3, retry_sleep=0, deadline=0.5)
    client.stop_on_incomplete = True
    started = clock.monotonic()
    with pytest.raises(llm.LLMConfigurationError, match="timed out"):
        client("m", "s", "agent text")
    assert clock.monotonic() - started < 1.0
