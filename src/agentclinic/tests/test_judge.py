import importlib
import json
import shutil
import sys
from pathlib import Path

import pytest

from agentclinic import prompts

PACKAGE_DIR = Path(__file__).resolve().parents[1] / "src" / "agentclinic"
TESTS_TEMPLATE = PACKAGE_DIR / "task-template" / "tests"
CASE = {"task_id": "medqa-ext-000", "correct_diagnosis": "Myasthenia gravis"}


@pytest.fixture
def judge(tmp_path):
    target = tmp_path / "tests"
    target.mkdir()
    for name in ("prompts", "llm"):
        shutil.copy(PACKAGE_DIR / f"{name}.py", target / f"{name}.py")
    shutil.copy(TESTS_TEMPLATE / "judge.py", target / "judge.py")
    for name in ("prompts", "llm", "judge"):
        sys.modules.pop(name, None)
    sys.path.insert(0, str(target))
    try:
        yield importlib.import_module("judge")
    finally:
        sys.path.remove(str(target))
        for name in ("prompts", "llm", "judge"):
            sys.modules.pop(name, None)


def _state(**overrides):
    state = {
        "task_id": "medqa-ext-000",
        "turns": 4,
        "max_turns": 20,
        "transcript": [],
        "diagnosis": "DIAGNOSIS READY: Myasthenia gravis",
        "submitted_at_turn": 4,
        "errors": [],
        "pending": None,
        "restarts": 0,
        "sealed": True,
        "simulator_unrecovered": False,
        "state_unrecovered": False,
        "persist_failures": 0,
    }
    state.update(overrides)
    return state


class FakeChat:
    def __init__(self, reply="Yes", fail=False):
        self.reply = reply
        self.fail = fail
        self.calls = []
        self.last_model = "gpt-4o-mini-2024-07-18"
        self.last_finish_reason = "stop"

    def __call__(self, model, system, user, **kwargs):
        self.calls.append((model, system, user))
        self.kwargs = kwargs
        if self.fail:
            raise RuntimeError("moderator endpoint down")
        return self.reply


def test_correct_diagnosis_scores_one(judge):
    chat = FakeChat("Yes")
    result = judge.grade(_state(), CASE, chat, "gpt-4o-mini")
    assert result["reward"] == 1 and result["correct"] is True
    assert chat.calls == [
        (
            "gpt-4o-mini",
            prompts.moderator_system_prompt(),
            prompts.moderator_user_prompt("Myasthenia gravis", "DIAGNOSIS READY: Myasthenia gravis"),
        )
    ]
    assert result["moderator_reply"] == "Yes" and result["moderator_served_model"] == "gpt-4o-mini-2024-07-18"


@pytest.mark.parametrize("reply, reward", [("yes", 1), ("Yes.", 0), ("No", 0), ("yes, same disease", 0)])
def test_moderator_rule(judge, reply, reward):
    assert judge.grade(_state(), CASE, FakeChat(reply), "gpt-4o-mini")["reward"] == reward


def test_no_diagnosis_scores_zero_without_calling_moderator(judge):
    chat = FakeChat()
    result = judge.grade(_state(diagnosis=None, submitted_at_turn=None, turns=20), CASE, chat, "gpt-4o-mini")
    assert result["reward"] == 0 and chat.calls == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"sealed": False},
        {"diagnosis": None, "pending": {"role": "patient", "started_at": 0}},
        {"simulator_unrecovered": True},
        {"diagnosis": None, "simulator_unrecovered": True},
        {"state_unrecovered": True},
        {"task_id": "medqa-ext-001"},
    ],
)
def test_infrastructure_problems_are_verifier_errors(judge, overrides):
    with pytest.raises(judge.VerifierError):
        judge.grade(_state(**overrides), CASE, FakeChat(), "gpt-4o-mini")


def test_recovered_errors_and_restarts_are_still_graded(judge):
    state = _state(errors=["patient: LLMError: blip"], restarts=1)
    assert judge.grade(state, CASE, FakeChat("Yes"), "gpt-4o-mini")["reward"] == 1
    no_diagnosis = _state(
        diagnosis=None, submitted_at_turn=None, turns=20, errors=["patient: LLMError: blip"], restarts=1
    )
    assert judge.grade(no_diagnosis, CASE, FakeChat(), "gpt-4o-mini")["reward"] == 0


@pytest.mark.parametrize("reply", ["", " ", " \n"])
def test_empty_completed_moderator_reply_scores_zero_by_the_upstream_rule(judge, reply):
    result = judge.grade(_state(), CASE, FakeChat(reply), "gpt-4o-mini-2024-07-18")
    assert result["reward"] == 0 and result["correct"] is False and result["moderator_reply"] == reply


def test_explicit_null_finish_reason_is_incomplete(judge):
    chat = FakeChat("Yes")
    chat.last_finish_reason = None
    chat.last_incomplete = True
    result = judge.grade(_state(), CASE, chat, "gpt-4o-mini-2024-07-18")
    assert result["reward"] == 0 and "did not complete" in result["reward_reason"]


def test_rejected_moderator_request_scores_zero_with_the_reason(judge):
    class Rejecting(FakeChat):
        def __call__(self, model, system, user, **kwargs):
            self.calls.append((model, system, user))
            error = RuntimeError("HTTP 400: invalid_prompt")
            error.request_rejected = True
            error.status = 400
            raise error

    result = judge.grade(_state(), CASE, Rejecting(), "gpt-4o-mini-2024-07-18")
    assert result["reward"] == 0 and "HTTP 400" in result["reward_reason"]


@pytest.mark.parametrize("reply", ["", "Ye", "Yes"])
def test_filtered_moderator_reply_scores_zero_with_the_reason(judge, reply):
    chat = FakeChat(reply)
    chat.last_finish_reason = "content_filter"
    result = judge.grade(_state(), CASE, chat, "gpt-4o-mini-2024-07-18")
    assert result["reward"] == 0 and result["correct"] is False
    assert result["moderator_finish_reason"] == "content_filter" and "content_filter" in result["reward_reason"]


def test_main_filtered_moderator_reply_writes_a_zero_reward(judge, tmp_path, monkeypatch):
    chat = FakeChat("Yes")
    chat.last_finish_reason = "content_filter"
    code, reward, result = _run_main(judge, tmp_path, _state(), chat, monkeypatch)
    assert code == 0 and reward.read_text() == "0"
    assert "content_filter" in json.loads(result.read_text())["reward_reason"]


def test_reply_without_finish_reason_keeps_the_upstream_rule(judge):
    chat = FakeChat("Yes")
    chat.last_finish_reason = None
    assert judge.grade(_state(), CASE, chat, "gpt-4o-mini-2024-07-18")["reward"] == 1


@pytest.mark.parametrize("reply", ["Yes", "No", "", "Ye"])
def test_truncated_moderator_reply_scores_zero_with_the_reason(judge, reply):
    chat = FakeChat(reply)
    chat.last_finish_reason = "length"
    result = judge.grade(_state(), CASE, chat, "gpt-4o-mini-2024-07-18")
    assert result["reward"] == 0 and result["correct"] is False
    assert result["moderator_finish_reason"] == "length" and "length" in result["reward_reason"]
    assert len(chat.calls) == 1


def test_main_truncated_moderator_reply_writes_a_zero_reward(judge, tmp_path, monkeypatch):
    chat = FakeChat("Yes")
    chat.last_finish_reason = "length"
    code, reward, result = _run_main(judge, tmp_path, _state(), chat, monkeypatch)
    assert code == 0 and reward.read_text() == "0"
    assert "length" in json.loads(result.read_text())["reward_reason"]


def test_completed_moderator_reply_keeps_the_upstream_rule(judge):
    result = judge.grade(_state(), CASE, FakeChat("Yes"), "gpt-4o-mini-2024-07-18")
    assert result["reward"] == 1 and result["reward_reason"] is None


def test_judge_client_stops_on_incomplete_replies(judge, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    chat = judge.make_chat()
    assert chat.stop_on_incomplete is True and chat.complete_reasons == ("stop",)


def test_moderator_configuration_failure_leaves_no_reward(judge, tmp_path, monkeypatch):
    import importlib

    llm = importlib.import_module("llm")

    class Misconfigured(FakeChat):
        def __call__(self, model, system, user, **kwargs):
            self.calls.append((model, system, user))
            raise llm.LLMConfigurationError(
                "the provider rejected the request configuration (HTTP 400: unsupported_parameter)"
            )

    code, reward, result = _run_main(judge, tmp_path, _state(), Misconfigured(), monkeypatch)
    assert code != 0 and not reward.exists() and "unsupported_parameter" in json.loads(result.read_text())["error"]


def test_judge_resend_keeps_the_reference_and_replaces_only_the_diagnosis(judge):
    chat = FakeChat("Yes")
    judge.grade(_state(), CASE, chat, "gpt-4o-mini-2024-07-18")
    assert chat.kwargs["probe_user"] == prompts.moderator_user_prompt(
        CASE["correct_diagnosis"], prompts.NEUTRAL_DIAGNOSIS
    )
    assert chat.calls[0][2] == prompts.moderator_user_prompt(CASE["correct_diagnosis"], _state()["diagnosis"])


def test_filter_on_the_reference_alone_is_a_configuration_failure(judge, monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if CASE["correct_diagnosis"] in body["messages"][1]["content"]:
                status, payload = 400, {"error": {"code": "content_filter", "param": "messages", "message": "filtered"}}
            else:
                status, payload = (
                    200,
                    {"model": "m", "choices": [{"message": {"content": "No"}, "finish_reason": "stop"}]},
                )
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("AGENTCLINIC_LLM_DEADLINE", "5")
    try:
        with pytest.raises(Exception) as caught:
            judge.grade(_state(), CASE, judge.make_chat(), "gpt-4o-mini-2024-07-18")
    finally:
        server.shutdown()
    assert type(caught.value).__name__ == "LLMConfigurationError"


def _run_main(judge, tmp_path, state, chat, monkeypatch):
    state_path = tmp_path / "logs" / "consultation_state.json"
    if state is not None:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state))
    case_path = tmp_path / "case.json"
    case_path.write_text(json.dumps(CASE))
    reward = tmp_path / "verifier" / "reward.txt"
    result = tmp_path / "verifier" / "result.json"
    monkeypatch.setattr(judge, "make_chat", lambda: chat)
    code = judge.main(
        ["--state", str(state_path), "--case", str(case_path), "--reward", str(reward), "--result", str(result)]
    )
    return code, reward, result


def test_main_writes_reward_and_result(judge, tmp_path, monkeypatch):
    code, reward, result = _run_main(judge, tmp_path, _state(), FakeChat("Yes"), monkeypatch)
    assert code == 0 and reward.read_text() == "1"
    assert json.loads(result.read_text())["correct_diagnosis"] == "Myasthenia gravis"


def test_main_moderator_failure_leaves_no_reward(judge, tmp_path, monkeypatch):
    code, reward, result = _run_main(judge, tmp_path, _state(), FakeChat(fail=True), monkeypatch)
    assert code != 0 and not reward.exists()
    assert "moderator endpoint down" in json.loads(result.read_text())["error"]


def test_main_missing_state_leaves_no_reward(judge, tmp_path, monkeypatch):
    code, reward, _ = _run_main(judge, tmp_path, None, FakeChat(), monkeypatch)
    assert code != 0 and not reward.exists()


def test_test_sh_clears_stale_reward_and_calls_judge():
    script = (TESTS_TEMPLATE / "test.sh").read_text()
    assert "rm -f /logs/verifier/reward.txt" in script
    assert "/root/logs/consultation_state.json" in script and "/tests/judge.py" in script


def test_make_chat_uses_env(judge, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("AGENTCLINIC_LLM_DEADLINE", "240")
    chat = judge.make_chat()
    assert chat.api_key == "sk-test" and chat.deadline == 240.0
