"""Unit tests for the verifier's port of TestSuiteBench scoring."""

import importlib.util
import sys
from pathlib import Path

import pytest

EVALUATE = Path(__file__).resolve().parents[1] / "src" / "testsuitebench" / "task-template" / "tests" / "evaluate.py"
spec = importlib.util.spec_from_file_location("tsb_evaluate", EVALUATE)
ev = importlib.util.module_from_spec(spec)
sys.modules["tsb_evaluate"] = ev
spec.loader.exec_module(ev)


def br(binary_id, role, statuses, error=None):
    return ev.BinaryResult(
        binary_id=binary_id,
        role=role,
        test_results=[ev.TestResult(n, s) for n, s in statuses.items()],
        error_code=error,
    )


def test_parse_results_statuses_and_reruns():
    xml = """<testsuites><testsuite name="s">
      <testcase classname="eval.test_a" name="test_pass"/>
      <testcase classname="eval.test_a" name="test_fail"><failure message="x"/></testcase>
      <testcase classname="eval.test_a" name="test_err"><error message="y"/></testcase>
      <testcase classname="eval.test_a" name="test_skip"><skipped/></testcase>
      <testcase classname="eval.test_a" name="test_flaky"><rerunFailure message="1st"/></testcase>
      <testcase classname="eval.test_a" name="test_flaky"/>
      <testcase classname="" name="bare"/>
    </testsuite></testsuites>"""
    got = {t.name: t.status for t in ev.parse_results(xml)}
    assert got == {
        "eval.test_a.test_pass": "passed",
        "eval.test_a.test_fail": "failure",
        "eval.test_a.test_err": "error",
        "eval.test_a.test_skip": "skipped",
        "eval.test_a.test_flaky": "passed",
        "bare": "passed",
    }


def test_parse_results_single_testsuite_root_and_invalid_chars():
    xml = '<testsuite name="s"><testcase classname="c" name="t\x01"/></testsuite>'
    assert [t.name for t in ev.parse_results(xml)] == ["c.t?"]


def test_parse_results_empty_raises():
    with pytest.raises(ev.StepError):
        ev.parse_results("   ")


def test_score_kills_flaky_and_errors():
    gt = [
        br("ground_truth", "ground_truth", {"a": "passed", "b": "passed", "c": "failure", "flaky": "passed"}),
        br("ground_truth", "ground_truth", {"a": "passed", "b": "passed", "c": "failure", "flaky": "failure"}),
        br("ground_truth", "ground_truth", {"a": "passed", "b": "passed", "c": "failure", "flaky": "passed"}),
    ]
    mutants = [
        br("m1", "candidate", {"a": "failure", "b": "passed", "c": "passed", "flaky": "passed"}),  # killed by a
        br("m2", "candidate", {"a": "passed", "b": "passed", "c": "passed", "flaky": "failure"}),  # flaky only: survives
        br("m3", "candidate", {"a": "passed", "b": "passed", "c": "failure", "flaky": "passed"}),  # survives
        br("m4", "candidate", {}, error="run_tests_timeout"),  # errored: not a kill
        br("m5", "candidate", {"a": "passed", "c": "passed", "flaky": "passed"}),  # b missing: killed
    ]
    s = ev.score(gt, mutants)
    assert s["n_mutants"] == 5
    assert s["killed_mutants"] == ["m1", "m5"]
    assert s["mutation_score"] == pytest.approx(2 / 5)
    assert s["n_flaky_tests"] == 1
    assert s["n_valid_tests"] == 2
    assert s["validity_rate"] == pytest.approx(2 / 4)


def test_score_ignores_unusable_reference_trials():
    gt = [
        br("ground_truth", "ground_truth", {}, error="run_tests_timeout"),
        br("ground_truth", "ground_truth", {"a": "passed"}),
    ]
    s = ev.score(gt, [br("m1", "candidate", {"a": "failure"})])
    assert s["validity_rate"] == 1.0
    assert s["mutation_score"] == 1.0


def test_score_subtest_parent_status():
    gt = [br("ground_truth", "ground_truth", {"t (sub1)": "passed", "t": "passed"})]
    # The mutant reports only the parent test, which failed: subtests inherit it.
    s = ev.score(gt, [br("m1", "candidate", {"t": "failure"})])
    assert s["killed_mutants"] == ["m1"]


def test_score_no_valid_tests_is_zero():
    gt = [br("ground_truth", "ground_truth", {"a": "failure"})]
    s = ev.score(gt, [br("m1", "candidate", {"a": "failure"})])
    assert s["mutation_score"] == 0.0
    assert s["validity_rate"] == 0.0


def test_filter_ignored_uses_function_name():
    res = br("x", "ground_truth", {"b1/eval.t.test_x[param-1]": "failure", "b1/eval.t.test_y": "passed"})
    ev.filter_ignored(res, {ev.test_function_name("b1/eval.t.test_x")})
    assert [t.name for t in res.test_results] == ["b1/eval.t.test_y"]


def test_restore_symlinks_from_manifest(tmp_path):
    import json
    import os

    eval_dir = tmp_path / "eval"
    (eval_dir / "fixtures").mkdir(parents=True)
    (eval_dir / ev.SYMLINK_MANIFEST).write_text(json.dumps([
        {"path": "fixtures/abs", "target": "/nonexistent"},
        {"path": "fixtures/rel", "target": "../../../../etc/bashrc"},
        {"path": "../escape", "target": "/x"},
        {"path": "/abs/escape", "target": "/x"},
    ]))
    assert ev.restore_symlinks(eval_dir) == 2
    assert os.readlink(eval_dir / "fixtures" / "abs") == "/nonexistent"
    assert os.readlink(eval_dir / "fixtures" / "rel") == "../../../../etc/bashrc"
    assert not (tmp_path / "escape").is_symlink()
    assert ev.restore_symlinks(tmp_path / "missing") == 0


def test_reference_trials_round_trip():
    gt = [
        br("ground_truth", "ground_truth", {"a": "passed", "b": "failure"}),
        br("ground_truth", "ground_truth", {"a": "passed"}, error="run_tests_timeout"),
    ]
    gt[0].seconds = 12.5
    loaded = ev.load_trials(ev.dump_trials(gt))
    assert loaded == gt
    mutant = [br("m1", "candidate", {"a": "failure", "b": "failure"})]
    assert ev.score(loaded, mutant) == ev.score(gt, mutant)
