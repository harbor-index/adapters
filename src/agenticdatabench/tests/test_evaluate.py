"""tests/evaluate.py, the adapter's port of upstream's Evaluator.evaluate.

The metric functions are replaced by stand-ins, so these tests cover only what
evaluate.py itself does: binding file names to paths, averaging the checks, a
missing output or a crashing check scoring 0 while the other checks still run,
the 120 s timeout scoring the checks it cut off 0 (as upstream's evaluator does
since v1.2.1), and writing no reward when the grader itself cannot run.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import sys
import time
import types

import pytest

TESTS_DIR = pathlib.Path(__file__).parents[1] / "src/agenticdatabench/task-template/tests"

CALLS: list[str] = []


def check(output, gold=None, score=1.0):
    """Stand-in metric: reads the output as a metric does, records the call."""
    CALLS.append(f"check {pathlib.Path(output).name}")
    pathlib.Path(output).read_text()  # FileNotFoundError when the agent didn't save it
    return {"score": score, "errors": []}


def bare(output, gold=None, score=1.0):
    CALLS.append("bare")
    return score


def boom(output, gold=None):
    CALLS.append("boom")
    raise RuntimeError("metric crashed")


def slow(output, gold=None):
    CALLS.append("slow")
    time.sleep(5)
    return {"score": 1.0}


@pytest.fixture
def evaluate(tmp_path, monkeypatch):
    stub = types.ModuleType("metrics")
    for f in (check, bare, boom, slow):
        setattr(stub, f.__name__, f)
    stub.__all__ = ["check", "bare", "boom", "slow"]
    monkeypatch.setitem(sys.modules, "metrics", stub)
    monkeypatch.syspath_prepend(str(TESTS_DIR))  # da_utils, as in the verifier
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # no __pycache__ in the template
    spec = importlib.util.spec_from_file_location("adb_evaluate_under_test", TESTS_DIR / "evaluate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.delitem(sys.modules, "da_utils", raising=False)

    tests, ws, logs = tmp_path / "tests", tmp_path / "workspace", tmp_path / "logs"
    (tests / "gold").mkdir(parents=True)
    ws.mkdir()
    mod.TESTS_DIR, mod.GOLD_DIR, mod.WORK_DIR, mod.LOG_DIR = tests, tests / "gold", ws, logs
    CALLS.clear()
    return mod


def run(mod, eval_func, outputs=("output.csv",), golds=("result.csv",), saved=("output.csv",)):
    config = {"id": "t_1", "domain": "t", "output_file_name": list(outputs), "gold_file_name": list(golds),
              "eval_func": eval_func}
    (mod.TESTS_DIR / "task_config.json").write_text(json.dumps(config))
    for g in golds:
        (mod.GOLD_DIR / g).write_text("gold")
    for s in saved:
        (mod.WORK_DIR / s).write_text("answer")
    mod.main()
    reward = float((mod.LOG_DIR / "reward.txt").read_text())
    return reward, json.loads((mod.LOG_DIR / "details.json").read_text())


def test_bind_paths_replaces_quoted_names_only(evaluate):
    names = {"out(1).csv": "/w/out(1).csv", "b.json": "/w/b.json"}
    func = "check('out(1).csv', gold=\"b.json\", note='xout(1).csv', other='b.jsonl')"
    assert evaluate.bind_paths(func, names) == (
        "check('/w/out(1).csv', gold=\"/w/b.json\", note='xout(1).csv', other='b.jsonl')"
    )
    with pytest.raises(ValueError, match="multiple matches"):
        evaluate.bind_paths("check('b.json', 'b.json')", names)


def test_checks_get_full_paths_and_the_reward_is_their_mean(evaluate):
    reward, details = run(
        evaluate,
        ["check('output.csv', 'result.csv')", "check('output.csv', 'result.csv', score=0.5)",
         "bare('output.csv', score=0.25)"],
    )
    assert reward == pytest.approx((1.0 + 0.5 + 0.25) / 3)
    assert details["scores"] == [1.0, 0.5, 0.25]
    assert CALLS == ["check output.csv", "check output.csv", "bare"]


def test_a_single_eval_func_string_is_one_check(evaluate):
    reward, details = run(evaluate, "check('output.csv', 'result.csv', score=0.5)")
    assert reward == 0.5 and details["scores"] == [0.5]


def test_a_score_that_is_not_a_finite_number_counts_as_0(evaluate):
    reward, details = run(evaluate, ["bare('output.csv', score=None)", "bare('output.csv', score='1.0')",
                                     "bare('output.csv', score=True)", "bare('output.csv', score=float('nan'))",
                                     "check('output.csv', 'result.csv', score=float('inf'))",
                                     "check('output.csv', 'result.csv')"])
    assert details["scores"] == [0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    assert reward == pytest.approx(1 / 6)


def test_a_missing_output_scores_0_and_grading_goes_on(evaluate):
    reward, details = run(
        evaluate,
        ["check('a.csv', 'result.csv')", "check('b.csv', 'result.csv')"],
        outputs=("a.csv", "b.csv"),
        saved=("b.csv",),
    )
    assert details["scores"] == [0.0, 1.0]
    assert reward == 0.5


def test_a_crashing_check_scores_0_and_grading_goes_on(evaluate):
    reward, details = run(
        evaluate,
        ["check('output.csv', 'result.csv')", "boom('output.csv')", "check('output.csv', 'result.csv')"],
    )
    assert CALLS == ["check output.csv", "boom", "check output.csv"]
    assert details["scores"] == [1.0, 0.0, 1.0]
    assert details["info"][1]["errors"] == ["metric crashed"]
    assert reward == pytest.approx(2 / 3)


def test_the_timeout_scores_the_checks_it_cut_off_0(evaluate, monkeypatch):
    assert evaluate.EVAL_TIMEOUT_SEC == 120  # upstream's --timeout_seconds default
    monkeypatch.setattr(evaluate, "EVAL_TIMEOUT_SEC", 1)
    start = time.monotonic()
    reward, details = run(
        evaluate,
        ["check('output.csv', 'result.csv')", "slow('output.csv')", "check('output.csv', 'result.csv')"],
    )
    assert time.monotonic() - start < 4
    assert CALLS == ["check output.csv", "slow"]
    assert details["scores"] == [1.0, 0.0, 0.0]  # the slow check and the one after it
    assert reward == pytest.approx(1 / 3)


@pytest.mark.parametrize(
    "eval_func",
    [
        ["check('output.csv', 'result.csv', note='output.csv')"],  # a name bound twice
        [],  # no checks: a broken config, not a score of 0
    ],
)
def test_no_reward_when_the_grader_cannot_run(evaluate, eval_func):
    with pytest.raises(ValueError):
        run(evaluate, eval_func)
    assert not (evaluate.LOG_DIR / "reward.txt").exists()
