"""Verifier tests on small hand-made fixtures. They need no dare-bench checkout."""

import json
import shutil
import subprocess
import sys

import pytest

from dare_bench.adapter import TEMPLATE_DIR

pytest.importorskip("sklearn")


def run_verifier(tmp_path, *, task, variant, target, label_rows, prediction_rows, metadata=None):
    tests = tmp_path / "tests"
    (tests / "labels").mkdir(parents=True)
    for name in ("verify.py", "dare_evaluation.py"):
        shutil.copy(TEMPLATE_DIR / "tests" / name, tests / name)
    (tests / "spec.json").write_text(
        json.dumps({"task_id": "fixture", "variant": variant, "metric": "m", "label": "gt.csv"})
    )
    if metadata is None:
        metadata = json.dumps({"question": {"target": target, "problem_type": task}})
    (tests / "metadata.json").write_text(metadata)
    (tests / "labels" / "gt.csv").write_text(label_rows)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    if prediction_rows is not None:
        (workspace / "prediction.csv").write_text(prediction_rows)
    logs = tmp_path / "logs"
    logs.mkdir()
    proc = subprocess.run(
        [sys.executable, str(tests / "verify.py"), "--workspace", str(workspace), "--tests", str(tests), "--logs", str(logs)],
        capture_output=True,
        text=True,
    )
    result_file = logs / "verifier_result.json"
    result = json.loads(result_file.read_text()) if result_file.exists() else {}
    return proc.returncode, result, (logs / "reward.txt").exists()


CLASS_V1 = dict(task="classification", variant="v1", target="label", label_rows="row_id,label\n1,A\n2,B\n")


def test_correct_prediction_scores_one(tmp_path):
    code, result, _ = run_verifier(tmp_path, **CLASS_V1, prediction_rows="row_id,label\n2,B\n1,A\n")
    assert code == 0 and result["reward"] == 1.0


def test_duplicate_key_cannot_stand_in_for_a_missing_key(tmp_path):
    # Upstream's evaluator alone scores this 1.0: the merge still has two rows, both row 1.
    code, result, _ = run_verifier(tmp_path, **CLASS_V1, prediction_rows="row_id,label\n1,A\n1,A\n")
    assert code == 0 and result["reward"] == 0.0
    assert result["error"] == "duplicate_prediction_keys"


def test_missing_key_scores_zero(tmp_path):
    code, result, _ = run_verifier(tmp_path, **CLASS_V1, prediction_rows="row_id,label\n1,A\n")
    assert code == 0 and result["reward"] == 0.0
    assert result["error"] == "row_count_mismatch_after_merge"


def test_extra_keys_are_ignored_like_upstream(tmp_path):
    code, result, _ = run_verifier(tmp_path, **CLASS_V1, prediction_rows="row_id,label\n1,A\n2,B\n3,C\n")
    assert code == 0 and result["reward"] == 1.0


def test_composite_keys_for_time_series_v2(tmp_path):
    ts_v2 = dict(
        task="time_series_analysis",
        variant="v2",
        target="sales",
        label_rows="store,date,sales\nx,2024-01,1.0\nx,2024-02,2.0\ny,2024-01,3.0\n",
    )
    code, result, _ = run_verifier(
        tmp_path / "ok", **ts_v2, prediction_rows="store,date,sales\ny,2024-01,3.0\nx,2024-01,1.0\nx,2024-02,2.0\n"
    )
    assert code == 0 and result["reward"] == 1.0 and result["id_columns"] == ["store", "date"]
    code, result, _ = run_verifier(
        tmp_path / "dup", **ts_v2, prediction_rows="store,date,sales\nx,2024-01,1.0\nx,2024-01,1.0\ny,2024-01,3.0\n"
    )
    assert code == 0 and result["reward"] == 0.0 and result["error"] == "duplicate_prediction_keys"


def test_missing_or_malformed_prediction_scores_zero(tmp_path):
    code, result, written = run_verifier(tmp_path / "missing", **CLASS_V1, prediction_rows=None)
    assert code == 0 and written and result["reward"] == 0.0
    code, result, written = run_verifier(tmp_path / "bad", **CLASS_V1, prediction_rows="")
    assert code == 0 and written and result["reward"] == 0.0


def test_prediction_that_breaks_the_scorer_scores_zero(tmp_path):
    # Text keys against integer keys make upstream's merge raise; that is the prediction's fault.
    code, result, written = run_verifier(tmp_path, **CLASS_V1, prediction_rows="row_id,label\nx,A\ny,B\n")
    assert code == 0 and written and result["reward"] == 0.0
    assert result["error"].startswith("evaluation_exception")


@pytest.mark.parametrize(
    "fixture",
    [
        {"metadata": "{not json"},
        {"metadata": json.dumps({"question": {"target": "label", "problem_type": "clustering"}})},
        {"metadata": json.dumps({"question": {"target": "missing", "problem_type": "classification"}})},
        {"variant": "v3"},
    ],
    ids=["unreadable-metadata", "unsupported-problem-type", "target-not-in-label", "unsupported-variant"],
)
def test_broken_fixture_is_an_infrastructure_error(tmp_path, fixture):
    task = {**CLASS_V1, **{k: v for k, v in fixture.items() if k != "metadata"}}
    code, result, written = run_verifier(
        tmp_path, **task, prediction_rows="row_id,label\n1,A\n2,B\n", metadata=fixture.get("metadata")
    )
    assert code == 1 and not written and "infrastructure_error" in result


@pytest.mark.parametrize(
    "task, variant, label_rows",
    [
        ("regression", "v2", "row_id,y\n1,invalid\n2,2.5\n"),
        ("regression", "v1", "row_id,y\n1,\n2,2.5\n"),
        ("time_series_analysis", "v1", "date,y\n2024-01,inf\n2024-02,2.0\n"),
        ("time_series_analysis", "v2", "date,y\n2024-01,1.0\n"),
        ("classification", "v2", "row_id,y\n1,\n2,B\n"),
    ],
    ids=["text-in-numeric-target", "missing-numeric-value", "infinite-value", "one-row-for-r2", "missing-class"],
)
def test_damaged_label_is_an_infrastructure_error(tmp_path, task, variant, label_rows):
    # The prediction is the label itself, so any score other than 1 would be the label's fault.
    code, result, written = run_verifier(
        tmp_path, task=task, variant=variant, target="y", label_rows=label_rows, prediction_rows=label_rows
    )
    assert code == 1 and not written and "infrastructure_error" in result


@pytest.mark.parametrize(
    "task, variant, label_rows",
    [
        ("regression", "v2", "row_id,y\n1,1.5\n2,2.5\n"),
        ("time_series_analysis", "v2", "date,y\n2024-01,1.0\n2024-02,2.0\n"),
        ("regression", "v1", "row_id,y\n1,1.5\n"),
    ],
    ids=["regression-v2", "time-series-v2", "one-row-regression-v1"],
)
def test_prediction_equal_to_a_valid_label_scores_one(tmp_path, task, variant, label_rows):
    code, result, _ = run_verifier(
        tmp_path, task=task, variant=variant, target="y", label_rows=label_rows, prediction_rows=label_rows
    )
    assert code == 0 and result["reward"] == 1.0


def test_non_numeric_prediction_for_numeric_target_still_scores_zero(tmp_path):
    label = "row_id,y\n1,1.5\n2,2.5\n"
    code, result, written = run_verifier(
        tmp_path, task="regression", variant="v2", target="y", label_rows=label, prediction_rows="row_id,y\n1,x\n2,2.5\n"
    )
    assert code == 0 and written and result["reward"] == 0.0
