"""Reward rules in the verifier (task-template/tests/grade.py), no judge calls."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import types

import pytest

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


def _all_failed():
    # What upstream writes when no attempt produced a verdict: every rubric filled with this
    # evidence, and the last attempt's error (here the usage-limit error seen in 161 saved results).
    return {"rubrics": [{"index": i, "passed": False, "evidence": "ClaudeCode judge failed: limit"} for i in range(3)],
            "judge": {"error": "Claude Code returned an error result: You've hit your limit", "tries": 3}}


def test_every_attempt_failed_is_a_judge_failure():
    result = _all_failed()
    passed, error = _grade().count_passed(result, 3)
    assert error and "every attempt" in error


def test_a_boolean_index_is_not_rubric_1():
    result = _result([(0, True), (2, True)])
    result["rubrics"].insert(1, {"index": True, "passed": True, "evidence": "ok"})
    passed, error = _grade().count_passed(result, 3)
    assert error and "not one each" in error


def _run_main(tmp_path, monkeypatch, replies, exit_codes=None):
    """Run grade.main() with the judge replaced by `replies`, one result per call,
    the judge process exiting with `exit_codes` (0 for every call by default)."""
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
        code = exit_codes[len(calls)] if exit_codes else 0
        calls.append(cmd)
        (g.CASE / "rubrics_judge--test.json").write_text(json.dumps(reply))
        return subprocess.CompletedProcess(cmd, code, "", "")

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


def test_a_judge_that_exits_nonzero_is_not_scored(tmp_path, monkeypatch):
    # A valid-shaped result left behind by a judge that exited 1 must not earn a reward.
    good = _result([(0, True), (1, True), (2, True)])
    code, calls, verifier = _run_main(tmp_path, monkeypatch, [good, good, good], exit_codes=[1, 1, 1])
    assert code == 1 and len(calls) == 3
    assert not (verifier / "reward.txt").exists()


def test_a_judge_that_exits_nonzero_is_judged_again(tmp_path, monkeypatch):
    first = _result([(0, True), (1, True), (2, True)])
    second = _result([(0, True), (1, False), (2, True)])
    code, calls, verifier = _run_main(tmp_path, monkeypatch, [first, second], exit_codes=[1, 0])
    assert code == 0 and len(calls) == 2
    assert (verifier / "reward.txt").read_text().strip() == str(2 / 3)


def _timed_out(verdicts, error="Timeout after 600.0s"):
    # What upstream's evaluate_task writes when the Claude Code runner reports a timeout or
    # an error but the session's last text already held a verdict list: the verdicts, plus
    # the error. "Timeout after 600.0s" is the runner's message for a timeout.
    result = _result(verdicts)
    result["judge"] = {"error": error, "tries": 1}
    return result


@pytest.mark.parametrize("message", ["Timeout after 600.0s", "Claude Code process exited with code 1"])
def test_verdicts_that_come_with_a_judge_error_are_not_scored(message):
    passed, error = _grade().count_passed(_timed_out([(0, True), (1, True), (2, True)], message), 3)
    assert passed == 0 and error and message in error


def test_a_judge_timeout_then_a_clean_verdict_scores_the_clean_one(tmp_path, monkeypatch):
    first = _timed_out([(0, True), (1, True), (2, True)])
    second = _result([(0, True), (1, False), (2, True)])
    code, calls, verifier = _run_main(tmp_path, monkeypatch, [first, second])
    assert code == 0 and len(calls) == 2
    assert (verifier / "reward.txt").read_text().strip() == str(2 / 3)
    assert json.loads((verifier / "grading.json").read_text())["judge_error"] is None


def test_judge_timeouts_every_time_leave_no_reward(tmp_path, monkeypatch):
    timed_out = _timed_out([(0, True), (1, True), (2, True)])
    code, calls, verifier = _run_main(tmp_path, monkeypatch, [timed_out, timed_out, timed_out])
    assert code == 1 and len(calls) == 3
    assert not (verifier / "reward.txt").exists()


def test_a_reply_with_no_usable_verdict_is_judged_again(tmp_path, monkeypatch):
    # Upstream parses {"rubrics": []} as an answer, keeps no row, fills every rubric with
    # "ClaudeCode judge failed: " and records no error: a malformed reply, not a failed run.
    empty = {"rubrics": [{"index": i, "passed": False, "evidence": "ClaudeCode judge failed: "} for i in range(3)],
             "judge": {"error": None, "tries": 1}}
    good = _result([(0, True), (1, False), (2, True)])
    code, calls, verifier = _run_main(tmp_path, monkeypatch, [empty, good])
    assert code == 0 and len(calls) == 2
    assert (verifier / "reward.txt").read_text().strip() == str(2 / 3)


def test_an_empty_list_with_a_runner_error_is_judged_again(tmp_path, monkeypatch):
    # Upstream stopped at its first try because a rubrics list parsed, but the list was
    # empty and the run reported an error: tries (1) < JUDGE_MAX_RETRIES (3), so not every
    # attempt failed.
    empty = {"rubrics": [{"index": i, "passed": False, "evidence": "ClaudeCode judge failed: x"} for i in range(3)],
             "judge": {"error": "Claude Code process exited with code 1", "tries": 1}}
    good = _result([(0, True), (1, False), (2, True)])
    code, calls, verifier = _run_main(tmp_path, monkeypatch, [empty, good])
    assert code == 0 and len(calls) == 2


def test_each_judge_attempt_starts_without_the_last_ones_files(tmp_path, monkeypatch):
    # A report left in CASE/raw by attempt 1 must not be visible to attempt 2.
    g = _grade()
    seen = []
    first = _result([(0, True), (1, True), (2, True)])
    second = _result([(0, True), (1, False), (2, True)])
    replies = [first, second]

    task, collected = tmp_path / "task", tmp_path / "collected"
    task.mkdir(); collected.mkdir()
    (task / "metadata.json").write_text('{"id": 1, "rubrics": ["a", "b", "c"]}')
    (collected / "collect.json").write_text('{"outputs": [], "retrievalMethod": "test"}')
    for name, value in (("TASK", task), ("COLLECTED", collected), ("VERIFIER", tmp_path / "verifier"), ("CASE", tmp_path / "case")):
        monkeypatch.setattr(g, name, value)

    def fake_judge(cmd, **kwargs):
        seen.append((g.CASE / "raw" / "report.json").exists())
        (g.CASE / "raw").mkdir(exist_ok=True)
        (g.CASE / "raw" / "report.json").write_text("{}")
        (g.CASE / "rubrics_judge--test.json").write_text(json.dumps(replies[len(seen) - 1]))
        return subprocess.CompletedProcess(cmd, 1 if len(seen) == 1 else 0, "", "")

    monkeypatch.setattr(g.subprocess, "run", fake_judge)
    assert g.main() == 0
    assert seen == [False, False]
    assert (tmp_path / "case" / "raw.attempt1" / "report.json").exists()


def test_a_judge_that_failed_every_attempt_is_not_rerun(tmp_path, monkeypatch):
    # Upstream already retried inside evaluate_task, so this is not judged again.
    code, calls, _ = _run_main(tmp_path, monkeypatch, [_all_failed()])
    assert code == 1 and len(calls) == 1


def _stream(*events):
    return "\n".join(json.dumps(e) for e in events) + "\n"


_CALL = {"type": "assistant", "message": {"content": [
    {"type": "text", "text": "Listing files."},
    {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}},
    {"type": "tool_use", "id": "t2", "name": "Read", "input": {"file_path": "/app/a.txt"}},
]}}
_RESULTS = {"type": "user", "message": {"content": [
    {"type": "tool_result", "tool_use_id": "t1", "content": "a.txt\nb.txt"},
    {"type": "tool_result", "tool_use_id": "t2", "content": [{"type": "text", "text": "hello"}], "is_error": True},
]}}


def test_trace_keeps_tool_output_raw_as_upstreams_runner_does():
    # baselines/ClaudeCode.js stores block.content as is (a string or a list of blocks).
    events = _grade().to_trace(_stream(_CALL, _RESULTS), "the prompt")
    assert events[0] == {"type": "text", "role": "user", "content": "the prompt", "timestamp": None}
    assert events[1]["content"] == "Listing files."
    bash, read = events[2], events[3]
    assert (bash["tool"], bash["input"], bash["output"], bash["isError"]) == ("Bash", {"command": "ls"}, "a.txt\nb.txt", False)
    assert (read["tool"], read["output"], read["isError"]) == ("Read", [{"type": "text", "text": "hello"}], True)


def test_judge_snapshot_sees_no_tool_output_as_upstream():
    # agent_as_a_judge.py _build_trace_snapshot: "output": item.get("output") if isinstance(..., dict) else {}
    events = _grade().to_trace(_stream(_CALL, _RESULTS), "p")
    seen = [e["output"] if isinstance(e["output"], dict) else {} for e in events if e["type"] == "tool"]
    assert seen == [{}, {}]


def test_a_tool_call_without_a_result_has_an_empty_output():
    events = _grade().to_trace(_stream(_CALL), "p")
    assert [e["output"] for e in events if e["type"] == "tool"] == [{}, {}]


# A stand-in for upstream's agent_as_a_judge.py: evaluate_task writes a passing
# verdict into the case dir it is given, and the command line below is
# upstream's (3fbd0f1), shortened: any subfolder with a metadata.json is a case.
_STUB_JUDGE = '''
import argparse, json, os

def evaluate_task(task_dir, *, eval_yaml_path, overwrite=False, max_retries=6, max_str_len=2000,
                  max_trace_items=30, max_output_files=10):
    meta = json.load(open(os.path.join(task_dir, "metadata.json")))
    n = len(meta.get("rubrics") or [])
    rows = [{"index": i, "passed": True, "evidence": "ok"} for i in range(n)]
    with open(os.path.join(task_dir, "rubrics_judge--stub.json"), "w") as f:
        json.dump({"rubrics": rows, "summary": {"total": n, "passed": n},
                   "called_with": [os.path.abspath(task_dir), eval_yaml_path, overwrite, max_retries]}, f)
    return {"success": True}

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--task-dir", required=True)
    p.add_argument("--eval-yaml", required=True)
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--max-retries", type=int, default=6)
    args = p.parse_args()
    task_dirs = [os.path.join(args.task_dir, e) for e in os.listdir(args.task_dir)
                 if os.path.isfile(os.path.join(args.task_dir, e, "metadata.json"))]
    for td in task_dirs or [args.task_dir]:
        evaluate_task(td, eval_yaml_path=args.eval_yaml, overwrite=args.overwrite, max_retries=args.max_retries)
'''


def test_an_output_named_metadata_json_is_graded_not_mistaken_for_a_case(tmp_path, monkeypatch):
    # Runs the real judge subprocess against the stand-in, so the call contract is exercised.
    g = _grade()
    task, collected, ev = tmp_path / "task", tmp_path / "collected", tmp_path / "eval" / "src"
    for d in (task, collected / "output", ev):
        d.mkdir(parents=True)
    (ev / "agent_as_a_judge.py").write_text(_STUB_JUDGE)
    (task / "metadata.json").write_text('{"id": 1, "rubrics": ["a", "b", "c"]}')
    (collected / "collect.json").write_text('{"outputs": [{"outputPath": "metadata.json"}], "retrievalMethod": "test"}')
    (collected / "output" / "metadata.json").write_text('{"note": "an output the agent wrote"}')
    for name, value in (("TASK", task), ("COLLECTED", collected), ("VERIFIER", tmp_path / "verifier"),
                        ("CASE", tmp_path / "case"), ("EVAL", tmp_path / "eval")):
        monkeypatch.setattr(g, name, value)
    monkeypatch.delenv("JUDGE_MAX_RETRIES", raising=False)
    assert g.main() == 0
    assert (tmp_path / "verifier" / "reward.txt").read_text().strip() == "1.0"
    called = json.loads((tmp_path / "verifier" / "rubrics_judge.json").read_text())["called_with"]
    assert called == [str(tmp_path / "case"), str(tmp_path / "case" / "judge.yaml"), True, 3]


_ODD_LINES = ["123", "null", "[1, 2]", '"a string"', "not json at all",
              '{"type": "assistant", "message": "no blocks"}',
              '{"type": "assistant", "message": {"content": "a string, not blocks"}}',
              '{"type": "assistant", "message": {"content": [1, "a", null]}}',
              '{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": ["t1"]}]}}']


def test_odd_log_lines_are_skipped_by_the_trace():
    # The log is `claude ... 2>&1 | tee`, so stderr lines are mixed into the stream-json.
    text = "\n".join(_ODD_LINES) + "\n" + _stream(_CALL, _RESULTS)
    assert _grade().to_trace(text, "p") == _grade().to_trace(_stream(_CALL, _RESULTS), "p")


def _collect(monkeypatch):
    # collect_outputs.py imports upstream's agent_runner, which exists only in the task image.
    monkeypatch.setitem(sys.modules, "agent_runner", types.ModuleType("agent_runner"))
    spec = importlib.util.spec_from_file_location("wsb_collect", ad.TEMPLATE_DIR / "environment" / "collect_outputs.py")
    mod = importlib.util.module_from_spec(spec)
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = before
    return mod


def test_collector_reads_the_final_answer_past_odd_log_lines(monkeypatch):
    text = "\n".join(_ODD_LINES + ['{"type": "result", "result": "first"}', "42",
                                   '{"type": "result", "result": "Saved /app/model_output/report.docx"}', "[]"])
    assert _collect(monkeypatch).final_text(text) == "Saved /app/model_output/report.docx"
