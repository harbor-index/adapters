"""The Harbor agent: model identity per stage, retries, error types. Needs Harbor."""

import asyncio
import json
import shutil
from pathlib import Path

import pytest

httpx = pytest.importorskip("httpx")
pytest.importorskip("harbor")

from harbor.models.agent.context import AgentContext
from harbor.models.trial.error_policy import policy_for

from medxpertqa_mm import agent as agent_module
from medxpertqa_mm.agent import MedXpertQALLMAgent

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "upstream_requests.json").read_text()
)
INSTRUCTION = FIXTURE["cases"][0]["instruction"]


class FakeEnvironment:
    def __init__(self, tmp_path):
        self.answer = tmp_path / "answer_in_env.txt"

    async def download_file(self, source_path, target_path):
        Path(target_path).write_bytes(b"\xff\xd8\xff\xd9")

    async def upload_file(self, source_path, target_path):
        assert target_path == "/app/answer.txt"
        shutil.copyfile(source_path, self.answer)


def _completion(model, text):
    return httpx.Response(
        200,
        json={
            "model": model,
            "choices": [{"finish_reason": "stop", "message": {"content": text}}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 3},
        },
    )


def _run(tmp_path, monkeypatch, handler, key="test-key"):
    async def no_sleep(_seconds):
        return None

    monkeypatch.setattr(agent_module.asyncio, "sleep", no_sleep)
    if key is None:
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    else:
        monkeypatch.setenv("OPENAI_API_KEY", key)
    monkeypatch.setenv("OPENAI_BASE_URL", "http://endpoint.invalid/v1")
    logs = tmp_path / "logs"
    logs.mkdir()
    agent = MedXpertQALLMAgent(
        logs_dir=logs,
        model_name="requested-model",
        transport=httpx.MockTransport(handler),
    )
    context, environment = AgentContext(), FakeEnvironment(tmp_path)
    asyncio.run(agent.run(INSTRUCTION, environment, context))
    return context, environment, logs


def test_records_the_served_model_of_each_stage_and_flags_a_mismatch(
    tmp_path, monkeypatch
):
    replies = iter(
        [_completion("model-v1", " thinking "), _completion("model-v2", " (C). ")]
    )
    context, environment, logs = _run(
        tmp_path, monkeypatch, lambda request: next(replies)
    )

    assert context.metadata["requested_model"] == "requested-model"
    assert context.metadata["served_models"] == {
        "rationale": "model-v1",
        "answer": "model-v2",
    }
    assert context.metadata["served_model_mismatch"] is True
    log = json.loads((logs / "conversation.json").read_text())
    assert log["served_models"] == {"rationale": "model-v1", "answer": "model-v2"}
    assert log["served_model_mismatch"] is True
    assert environment.answer.read_text() == "(C)."


def test_same_served_model_is_not_flagged(tmp_path, monkeypatch):
    replies = iter([_completion("model-v1", "thinking"), _completion("model-v1", "B")])
    context, _, _ = _run(tmp_path, monkeypatch, lambda request: next(replies))
    assert context.metadata["served_models"] == {
        "rationale": "model-v1",
        "answer": "model-v1",
    }
    assert context.metadata["served_model_mismatch"] is False


def test_transient_errors_are_retried_like_the_openai_client(tmp_path, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) <= 2:  # two failures, then the client's second retry succeeds
            return httpx.Response(503, text="overloaded")
        return _completion("m", "thinking" if len(calls) == 3 else "D")

    _, environment, _ = _run(tmp_path, monkeypatch, handler)
    assert environment.answer.read_text() == "D"
    assert len(calls) == 4


def test_failing_requests_follow_upstream_and_raise_api_error(tmp_path, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500, text="down")

    with pytest.raises(agent_module.ApiError, match="failed 10 times"):
        _run(tmp_path, monkeypatch, handler)
    # Each stage: 10 upstream attempts x (1 request + 2 client retries). Like upstream,
    # the second stage is still sent after the first one failed.
    assert len(calls) == 60
    second_turn = json.loads(calls[-1].content)["messages"]
    assert second_turn[-2] == {"role": "assistant", "content": "No answer provided."}
    log = json.loads((tmp_path / "logs" / "conversation.json").read_text())
    assert log["error"].startswith("ApiError")
    assert not (tmp_path / "answer_in_env.txt").exists()


def test_non_retryable_status_is_one_request_per_attempt(tmp_path, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(400, text="unsupported parameter: logprobs")

    with pytest.raises(agent_module.ApiError):
        _run(tmp_path, monkeypatch, handler)
    assert len(calls) == 20  # 10 attempts per stage, no client retries on a 400


def test_content_filter_is_answered_like_upstream(tmp_path, monkeypatch):
    def handler(request):
        return httpx.Response(400, json={"error": {"code": "content_filter"}})

    _, environment, _ = _run(tmp_path, monkeypatch, handler)
    assert environment.answer.read_text() == "No answer provided: content_filter."


def test_missing_key_fails_before_any_request(tmp_path, monkeypatch):
    calls = []
    with pytest.raises(agent_module.AgentAuthenticationError):
        _run(tmp_path, monkeypatch, lambda request: calls.append(request), key=None)
    assert calls == []


@pytest.mark.parametrize(
    "status, error", [(401, "AgentAuthenticationError"), (404, "ModelNotFoundError")]
)
def test_rejected_key_or_unknown_model_is_not_retried(
    tmp_path, monkeypatch, status, error
):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, text="nope")

    with pytest.raises(getattr(agent_module, error)):
        _run(tmp_path, monkeypatch, handler)
    assert len(calls) == 1


def test_harbor_policy_for_the_error_types():
    api = policy_for(agent_module.ApiError.__name__)
    assert (api.should_retry, api.has_valid_reward) == (True, False)
    for error in (
        agent_module.AgentAuthenticationError,
        agent_module.ModelNotFoundError,
    ):
        policy = policy_for(error.__name__)
        assert (policy.should_retry, policy.should_grade, policy.has_valid_reward) == (
            False,
            False,
            False,
        )


def test_sdk_retry_rules():
    assert agent_module.sdk_should_retry(httpx.Response(429))
    assert agent_module.sdk_should_retry(httpx.Response(502))
    assert not agent_module.sdk_should_retry(httpx.Response(400))
    assert not agent_module.sdk_should_retry(
        httpx.Response(500, headers={"x-should-retry": "false"})
    )
    assert agent_module.sdk_should_retry(
        httpx.Response(400, headers={"x-should-retry": "true"})
    )
    assert agent_module.sdk_retry_delay(0, httpx.Headers({"retry-after": "7"})) == 7
    assert 0.375 <= agent_module.sdk_retry_delay(0) <= 0.5
    assert 6.0 <= agent_module.sdk_retry_delay(9) <= 8.0


def test_failed_first_stage_is_not_graded_even_if_the_second_succeeds(
    tmp_path, monkeypatch
):
    calls = []

    def handler(request):
        calls.append(request)
        if len(json.loads(request.content)["messages"]) <= 2:
            return httpx.Response(500, text="down")
        return _completion("m", "(B)")

    with pytest.raises(agent_module.ApiError, match="failed 10 times"):
        _run(tmp_path, monkeypatch, handler)
    assert len(calls) == 31  # 30 for the failed first stage, 1 for the second
    assert not (tmp_path / "answer_in_env.txt").exists()
