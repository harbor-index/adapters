"""Regression tests for the verifier's file reading and answer parsing, and the deferred
judge's bookkeeping.

No test calls a judge model: requests go to an httpx mock transport, and the deferred-judge
tests replace ``grade()`` with a stub. Run from src/exp-bench:

    uv run --group dev pytest tests
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import httpx
import openai
import pytest

ROOT = Path(__file__).resolve().parents[1]
JUDGE_PY = ROOT / "src" / "exp_bench" / "task-template" / "tests" / "judge.py"
JUDGE_DEFERRED_PY = ROOT / "scripts" / "judge_deferred.py"
ANSWER_FILE = "answer_eval_gen.json"


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def judge(tmp_path, monkeypatch):
    j = load(JUDGE_PY, "exp_bench_judge_under_test")
    (tmp_path / "workspace").mkdir()
    (tmp_path / "verifier").mkdir()
    monkeypatch.setattr(j, "WORKSPACE", tmp_path / "workspace")
    monkeypatch.setattr(j, "VERIFIER_DIR", tmp_path / "verifier")
    return j


def collect(judge, content: bytes) -> dict:
    (judge.WORKSPACE / ANSWER_FILE).write_bytes(content)
    return judge.collect_agent_output(ANSWER_FILE)


def nested(opening: str, closing: str, depth: int, inner: str = "1") -> str:
    return opening * depth + inner + closing * depth


def deepest_parsed_design() -> int:
    """The deepest `design` nesting this interpreter's json.loads accepts."""

    def parses(depth: int) -> bool:
        try:
            json.loads('{"design":' + nested('{"a":', "}", depth) + ',"conclusion":"c"}')
            return True
        except RecursionError:
            return False

    lo, hi = 1, 200_000
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if parses(mid) else (lo, mid - 1)
    return lo


DIGITS = "9" * 4500

NO_ANSWER = {
    "lone brace": "{",
    "4,500-digit integer": '{"design": ' + DIGITS + ', "conclusion": "c"}',
    "raw newline and 4,500-digit integer": '{"design": "a\nb", "conclusion": ' + DIGITS + "}",
    "[ nested 100,000 deep": nested("[", "]", 100_000),
    '{"a": nested 100,000 deep': nested('{"a":', "}", 100_000),
    "lone surrogate": '{"design": "d", "conclusion": "\\ud800"}',
    "truncated emoji escape": '{"design": "d", "conclusion": "smile \\ud83d"}',
    "raw newline and lone surrogate": '{"design": "a\nb", "conclusion": "\\udfff"}',
    "wrong keys": '{"design": "d"}',
}

ACCEPTED = {
    "plain answer": ('{"design": "d", "conclusion": "c"}', "c"),
    "complete emoji escape": ('{"design": "d", "conclusion": "smile \\ud83d\\ude00"}', "smile \U0001f600"),
    "raw newline (repaired)": ('{"design": "a\nb", "conclusion": "c"}', "c"),
    "non-ASCII text": ('{"design": "d", "conclusion": "über 5 µm"}', "über 5 µm"),
    "design nested 50 deep": ('{"design": ' + nested('{"a":', "}", 50) + ', "conclusion": "c"}', "c"),
}


@pytest.mark.parametrize("content", NO_ANSWER.values(), ids=NO_ANSWER.keys())
def test_unusable_answer_files_count_as_no_answer(judge, content):
    result = collect(judge, content.encode())
    assert set(result) == {"no_answer"}
    saved = (judge.VERIFIER_DIR / "eval_gen.json").read_bytes()
    assert saved == content.encode() or b"no_answer" in saved


@pytest.mark.parametrize("content,conclusion", ACCEPTED.values(), ids=ACCEPTED.keys())
def test_usable_answer_files_are_accepted(judge, content, conclusion):
    result = collect(judge, content.encode())
    assert set(result) == {"design", "conclusion"}
    assert result["conclusion"] == conclusion


def test_answers_at_the_parser_depth_limit_can_be_saved(judge):
    """N3: an answer the parser accepts must also fit in judge_inputs.json."""
    limit = deepest_parsed_design()
    for depth in range(limit - 12, limit + 1):
        result = collect(judge, ('{"design":' + nested('{"a":', "}", depth) + ',"conclusion":"c"}').encode())
        if "no_answer" not in result:
            inputs = {"judge_model": "m", "output_json": result}
            json.dumps(inputs)  # as the verifier writes judge_inputs.json
            json.dumps({"trial": json.loads(json.dumps(inputs))})


def test_accepted_answers_can_be_sent_to_the_judge(judge):
    """B2b: every accepted answer must survive the judge request's UTF-8 JSON body."""
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={
            "id": "stub", "object": "chat.completion", "created": 0, "model": "stub",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": '{"conclusion_score": "correct"}'}}],
        })

    judge.CLIENT = openai.OpenAI(api_key="stub", base_url="http://judge.invalid/v1", max_retries=0,
                                 http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    for content, _ in ACCEPTED.values():
        answer = collect(judge, content.encode())
        reply = judge.llm_query_plain(f"design_output: {answer['design']}\nconclusion_output: {answer['conclusion']}",
                                      {"conclusion_score": judge.ERR})
        assert reply == {"conclusion_score": "correct"}
    assert len(bodies) == len(ACCEPTED)


# --------------------------------------------------------------------------- bounded reads


@pytest.fixture
def small_limits(judge, tmp_path, monkeypatch):
    """The judge with an agent log directory and small read limits; logs are not cut to tokens."""
    logs = tmp_path / "agent"
    logs.mkdir()
    monkeypatch.setattr(judge, "AGENT_LOG_DIR", logs)
    monkeypatch.setattr(judge, "ANSWER_LIMIT", 100)
    monkeypatch.setattr(judge, "AGENT_LOG_LIMIT", 100)
    monkeypatch.setattr(judge, "truncate_to_budget", lambda text, budget: text)
    return judge, logs


def test_oversized_answer_files_count_as_no_answer(small_limits):
    judge, _ = small_limits
    at_limit = json.dumps({"design": "d", "conclusion": "c"}).ljust(100)
    assert collect(judge, at_limit.encode())["conclusion"] == "c"
    result = collect(judge, (at_limit + " ").encode())
    assert set(result) == {"no_answer"}
    assert not (judge.WORKSPACE / ANSWER_FILE).exists()  # else it would be in the judged patch
    assert json.loads((judge.VERIFIER_DIR / "eval_gen.json").read_text()) == result


@pytest.mark.parametrize("name", ["claude-code.txt", "other-agent.log"])
def test_logs_over_the_limit_keep_head_and_tail(small_limits, name):
    judge, logs = small_limits
    header = "" if name == "claude-code.txt" else f"===== {name} =====\n"
    fits = "a" * (100 - len(header))
    (logs / name).write_text(fits)
    assert judge.read_agent_logs() == header + fits
    (logs / name).write_text("H" * 60 + "m" * 1000 + "T" * 60)
    text = judge.read_agent_logs()
    assert text.startswith((header + "H" * 50)[:50]) and text.endswith("T" * 50)
    assert "m" not in text.replace(judge.LOG_CUT, "")
    assert len(text) <= 100 + len(judge.LOG_CUT)


def test_many_logs_are_bounded_together(small_limits):
    judge, logs = small_limits
    for i in range(50):
        (logs / f"{i:02}.log").write_text(f"<{i:02}>" * 10)
    whole = "\n".join(f"===== {i:02}.log =====\n" + f"<{i:02}>" * 10 for i in range(50))
    assert judge.read_agent_logs() == whole[:50] + judge.LOG_CUT + whole[-50:]


def test_git_pointers_are_bounded_and_must_be_files(judge, tmp_path, monkeypatch):
    monkeypatch.setattr(judge, "GIT_POINTER_LIMIT", 20)
    pointer = tmp_path / ".git"
    pointer.write_text("gitdir: ../x\n" + "y" * 1000)
    assert judge.read_git_pointer(pointer) == "gitdir: ../x\nyyyyyyy"
    pointer.unlink()
    pointer.symlink_to("/dev/zero")
    assert judge.read_git_pointer(pointer) == ""


# --------------------------------------------------------------------------- deferred judge

REWARD_BY_MODEL = {"org/model": 1.0, "org_model": 0.0, "org model": 1.0, "deepseek-flash": 0.0}


@pytest.fixture
def deferred(tmp_path, monkeypatch):
    """judge_deferred with a stub grade() that counts calls and scores by model name."""
    jd = load(JUDGE_DEFERRED_PY, "exp_bench_judge_deferred_under_test")
    j = load(JUDGE_PY, "exp_bench_judge_for_deferred")
    calls = []

    def grade(spec, output_json, patch, agent_logs=None, execution=None):
        calls.append(j.JUDGE_MODEL)
        rewards = {"reward": REWARD_BY_MODEL[j.JUDGE_MODEL]}
        j.write_result(j.VERIFIER_DIR / "reward.json", json.dumps(rewards))
        return rewards

    monkeypatch.setattr(j, "grade", grade)
    monkeypatch.setattr(jd, "load_judge", lambda: j)
    job = tmp_path / "job"
    verifier = job / "trial01" / "verifier"
    verifier.mkdir(parents=True)
    (verifier / "judge_inputs.json").write_text(json.dumps({
        "judge_model": "deepseek-flash", "oracle_validation": False, "exec_check": True,
        "spec": {}, "output_json": {"design": "d", "conclusion": "c"}, "patch": "",
        "agent_logs": "", "execution": {"execution_success": False},
    }))

    def run(model: str, force: bool = False) -> tuple[int, dict]:
        before = len(calls)
        monkeypatch.setattr(j, "JUDGE_MODEL", model)
        monkeypatch.setattr(sys, "argv", ["judge_deferred.py", str(job)] + (["--force"] if force else []))
        jd.main()
        summary = json.loads((job / f"deferred_judge_results_{jd.path_name(model)}.json").read_text())
        return len(calls) - before, summary

    return jd, job, run


def test_judge_models_never_share_results(deferred):
    """B1: Yiminnn's sequence; each exact model name keeps its own results."""
    jd, job, run = deferred
    steps = [  # model, force, expected gradings, expected reward
        ("org/model", False, 1, 1.0),
        ("org_model", False, 1, 0.0),
        ("org_model", True, 1, 0.0),
        ("org/model", False, 0, 1.0),
        ("org model", False, 1, 1.0),
        ("deepseek-flash", False, 1, 0.0),
    ]
    for model, force, gradings, reward in steps:
        n, summary = run(model, force)
        assert (n, summary["trial01"]["reward"]) == (gradings, reward), (model, force)
    dirs = sorted(p.name for p in job.glob("deferred-*"))
    assert dirs == sorted(f"deferred-{jd.path_name(m)}" for m in REWARD_BY_MODEL)
    for model in REWARD_BY_MODEL:
        assert (job / f"deferred-{jd.path_name(model)}" / "trial01" / "judge_model.txt").read_text() == model


@pytest.mark.parametrize("tamper", ["overwrite", "delete"])
def test_results_without_the_exact_model_name_are_not_reused(deferred, tamper):
    jd, job, run = deferred
    assert run("org/model") == (1, {"trial01": {"reward": 1.0}})
    stamp = job / f"deferred-{jd.path_name('org/model')}" / "trial01" / "judge_model.txt"
    stamp.write_text("org_model") if tamper == "overwrite" else stamp.unlink()
    # N2: the summary is rewritten without the skipped trial instead of keeping its old reward.
    assert run("org/model") == (0, {})
    assert run("org/model", force=True) == (1, {"trial01": {"reward": 1.0}})
