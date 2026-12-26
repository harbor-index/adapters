import base64
import io

import pytest
from PIL import Image

from harbor.agents.installed.base import ApiError, ApiRateLimitError

from mmstar.parity_agent import FAIL_MSG, HTTPStatusError, api_failure, build_payload, encode_image, generate, post_once
from mmstar.upstream import build_prompt


def test_prompt_is_upstream_build_prompt():
    q = "Which one?\nOptions: A: x, B: y, C: z, D: w"
    assert build_prompt(q) == "Question: Which one?\nOptions: A: x, B: y, C: z, D: w\n"


def test_image_is_thumbnailed_jpeg():
    buf = io.BytesIO()
    Image.new("RGB", (1200, 600), "red").save(buf, format="JPEG")
    img = Image.open(io.BytesIO(base64.b64decode(encode_image(buf.getvalue()))))
    assert img.format == "JPEG" and max(img.size) == 512 and img.size == (512, 256)


def test_payload_matches_openai_wrapper_defaults():
    payload = build_payload("gpt-4o-mini-2024-07-18", "Question: q\n", "AAAA")
    assert payload == {
        "model": "gpt-4o-mini-2024-07-18",
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA", "detail": "low"}},
            {"type": "text", "text": "Question: q\n"},
        ]}],
        "max_tokens": 1024,
        "n": 1,
        "temperature": 0,
    }


def test_failed_requests_become_fail_message(monkeypatch):
    import mmstar.parity_agent as agent

    calls = []

    def boom(*args, **kwargs):
        calls.append(1)
        raise ConnectionError("down")

    monkeypatch.setattr(agent, "post_once", boom)
    monkeypatch.setattr(agent.time, "sleep", lambda s: None)
    answer, raw, attempts, error = generate({}, "http://x", "k", 1)
    assert answer == FAIL_MSG and attempts == 5 and len(calls) == 5 and "down" in error


def test_empty_answer_is_retried(monkeypatch):
    import mmstar.parity_agent as agent

    answers = iter(["", "B"])
    monkeypatch.setattr(agent, "post_once", lambda *a, **k: (next(answers), {"choices": [{}]}))
    monkeypatch.setattr(agent.time, "sleep", lambda s: None)
    answer, raw, attempts, error = generate({}, "http://x", "k", 1)
    assert answer == "B" and attempts == 2


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.text = str(body)

    def json(self):
        return self._body


def test_non_2xx_is_an_error_not_an_answer(monkeypatch):
    import requests

    import mmstar.parity_agent as agent

    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResponse(429, {"error": {"message": "Rate limit"}}))
    with pytest.raises(HTTPStatusError) as e:
        post_once({}, "http://x", "k", 1)
    assert e.value.status == 429
    monkeypatch.setattr(agent.time, "sleep", lambda s: None)
    answer, raw, attempts, error = generate({}, "http://x", "k", 1)
    assert answer == FAIL_MSG and attempts == 5 and error.startswith("HTTP 429")
    assert isinstance(api_failure(error, attempts), ApiRateLimitError)


def test_other_failures_raise_api_error():
    err = api_failure("HTTP 401: invalid key", 5)
    assert isinstance(err, ApiError) and not isinstance(err, ApiRateLimitError)
    assert "HTTP 401" in str(err)


def test_success_returns_stripped_answer(monkeypatch):
    import requests

    body = {"choices": [{"message": {"content": " B \n"}}]}
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResponse(200, body))
    assert post_once({}, "http://x", "k", 1) == ("B", body)
