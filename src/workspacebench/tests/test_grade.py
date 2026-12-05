"""Reward rules in the verifier (task-template/tests/grade.py), no judge calls."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys

from workspacebench import adapter as ad


def _grade():
    spec = importlib.util.spec_from_file_location("wsb_grade", ad.TEMPLATE_DIR / "tests" / "grade.py")
    mod = importlib.util.module_from_spec(spec)
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ inside the task template
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = before
    return mod


def _result(verdicts):
    return {"rubrics": [{"index": i, "passed": p, "evidence": "ok"} for i, p in verdicts],
            "summary": {"total": len(verdicts), "passed": sum(p for _, p in verdicts)}}


def test_reward_counts_one_verdict_per_rubric():
    assert _grade().count_passed(_result([(0, True), (1, False), (2, True)]), 3) == (2, None)


def test_a_skipped_rubric_is_a_judge_failure_not_a_pass():
    # en-202's counted oracle trial: 25 rubrics, the judge returned 24 verdicts (no index 1),
    # all passed; upstream scored 24/24 = 1.0.
    verdicts = [(i, True) for i in range(25) if i != 1]
    passed, error = _grade().count_passed(_result(verdicts), 25)
    assert error and "not one each" in error


def test_a_repeated_rubric_is_a_judge_failure():
    passed, error = _grade().count_passed(_result([(0, True), (0, True), (2, False)]), 3)
    assert error


def test_every_attempt_failed_is_a_judge_failure():
    result = {"rubrics": [{"index": i, "passed": False, "evidence": "ClaudeCode judge failed: timeout"} for i in range(3)]}
    passed, error = _grade().count_passed(result, 3)
    assert error and "every attempt" in error


def test_a_boolean_index_is_not_rubric_1():
    result = _result([(0, True), (2, True)])
    result["rubrics"].insert(1, {"index": True, "passed": True, "evidence": "ok"})
    passed, error = _grade().count_passed(result, 3)
    assert error and "not one each" in error


def _run_main(tmp_path, monkeypatch, replies):
    """Run grade.main() with the judge replaced by `replies`, one result per call."""
    g = _grade()
    task, collected = tmp_path / "task", tmp_path / "collected"
    task.mkdir()
    collected.mkdir()
    (task / "metadata.json").write_text('{"id": 1, "rubrics": ["a", "b", "c"]}')
    (collected / "collect.json").write_text('{"outputs": [], "retrievalMethod": "test"}')
    monkeypatch.setattr(g, "TASK", task)
    monkeypatch.setattr(g, "COLLECTED", collected)
    monkeypatch.setattr(g, "VERIFIER", tmp_path / "verifier")
    monkeypatch.setattr(g, "CASE", tmp_path / "case")
    calls = []

    def fake_judge(cmd, **kwargs):
        reply = replies[len(calls)]
        calls.append(cmd)
        (g.CASE / "rubrics_judge--test.json").write_text(json.dumps(reply))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(g.subprocess, "run", fake_judge)
    return g.main(), calls, tmp_path / "verifier"


def test_a_malformed_reply_is_judged_again(tmp_path, monkeypatch):
    bad = _result([(0, True), (2, True)])
    good = _result([(0, True), (1, False), (2, True)])
    code, calls, verifier = _run_main(tmp_path, monkeypatch, [bad, good])
    assert code == 0 and len(calls) == 2
    assert (verifier / "reward.txt").read_text().strip() == str(2 / 3)


def test_malformed_replies_every_time_are_a_verifier_error(tmp_path, monkeypatch):
    bad = _result([(0, True), (2, True)])
    code, calls, verifier = _run_main(tmp_path, monkeypatch, [bad, bad, bad])
    assert code == 1 and len(calls) == 3
    assert not (verifier / "reward.txt").exists()


def test_a_judge_that_failed_every_attempt_is_not_rerun(tmp_path, monkeypatch):
    failed = {"rubrics": [{"index": i, "passed": False, "evidence": "ClaudeCode judge failed: timeout"} for i in range(3)]}
    code, calls, _ = _run_main(tmp_path, monkeypatch, [failed])
    assert code == 1 and len(calls) == 1
