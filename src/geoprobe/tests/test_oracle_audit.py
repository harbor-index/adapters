import json
import math
import sys

import pytest

from geoprobe.rewards import encode_metrics
from scripts import check_oracle


@pytest.mark.parametrize("change", [
    "consistent", "rounding", "wrong_value", "missing_key", "extra_key",
    "nonfinite", "nonnumeric", "boolean", "missing_rewards",
])
def test_oracle_audit_requires_matching_harbor_rewards(tmp_path, monkeypatch, change):
    case = {"sample_id": "reference-case", "benchmark": "vlm_reference",
            "primary_metric": "exact_match"}
    native = {"sample_id": case["sample_id"], "submission_valid": True, "exact_match": True}
    rewards = encode_metrics(case, native)
    key = "vlm_reference__exact_match__sum"
    if change == "rounding":
        rewards[key] = math.nextafter(1.0, 2.0)
    elif change == "wrong_value":
        rewards[key] = 0.0
    elif change == "missing_key":
        del rewards[key]
    elif change == "extra_key":
        rewards["unexpected"] = 1.0
    elif change == "nonfinite":
        rewards[key] = float("nan")
    elif change == "nonnumeric":
        rewards[key] = "1.0"
    elif change == "boolean":
        rewards[key] = True
    elif change == "missing_rewards":
        rewards = None

    job = tmp_path / "job"
    verifier = job / "trial" / "verifier"
    verifier.mkdir(parents=True)
    (job / "result.json").write_text(json.dumps({"finished_at": "completed"}))
    (verifier / "native-metrics.json").write_text(json.dumps(native))
    (verifier.parent / "result.json").write_text(json.dumps({
        "task_name": "embodied-agent-arena/geoprobe-reference-case",
        "agent_info": {"name": "oracle"}, "verifier_result": {"rewards": rewards},
    }))
    output = tmp_path / "audit.json"
    monkeypatch.setattr(check_oracle, "load_cases", lambda _: [case])
    monkeypatch.setattr(sys, "argv", ["check_oracle.py", "--job-dir", str(job),
                                      "--data-root", str(tmp_path), "--output", str(output)])

    matches = change in {"consistent", "rounding"}
    assert check_oracle.main() == (0 if matches else 1)
    report = json.loads(output.read_text())
    assert report["completed_tasks"] == 1
    assert report["missing_samples"] == []
    assert report["reward_consistency"]["checked_tasks"] == 1
    assert report["reward_consistency"]["matching_tasks"] == int(matches)
    assert report["reward_consistency"]["mismatched_tasks"] == int(not matches)
    if matches:
        assert report["failures"] == []
        assert report["aggregated_native_metrics"]["vlm_reference__exact_match"] == pytest.approx(1.0)
    else:
        assert report["failures"][0]["sample"] == case["sample_id"]
        assert report["failures"][0]["reason"] in {"harbor_reward_mismatch", "missing_or_invalid_harbor_rewards"}
        assert report["aggregated_native_metrics"]["missing_trials"] == 1
        assert report["aggregated_native_metrics"]["recorded_cases"] == 0
        if change == "missing_key":
            assert report["failures"][0]["missing_keys"] == [key]
        elif change == "extra_key":
            assert report["failures"][0]["unexpected_keys"] == ["unexpected"]
        elif change != "missing_rewards":
            assert report["failures"][0]["mismatched_values"] == [key]


@pytest.mark.parametrize("swapped", [False, True])
def test_oracle_audit_rejects_swapped_case_artifacts(tmp_path, monkeypatch, swapped):
    cases = [{"sample_id": f"reference_{i}", "benchmark": "vlm_reference",
              "primary_metric": "exact_match"} for i in range(2)]
    job = tmp_path / "job"
    for i, case in enumerate(cases):
        native_case = cases[1 - i] if swapped else case
        native = {"sample_id": native_case["sample_id"], "submission_valid": True, "exact_match": True}
        verifier = job / f"trial-{i}" / "verifier"
        verifier.mkdir(parents=True)
        (verifier / "native-metrics.json").write_text(json.dumps(native))
        (verifier.parent / "result.json").write_text(json.dumps({
            "task_name": f"embodied-agent-arena/geoprobe-reference-{i}",
            "agent_info": {"name": "oracle"},
            "verifier_result": {"rewards": encode_metrics(native_case, native)},
        }))
    (job / "result.json").write_text(json.dumps({"finished_at": "completed"}))
    output = tmp_path / "audit.json"
    monkeypatch.setattr(check_oracle, "load_cases", lambda _: cases)
    monkeypatch.setattr(sys, "argv", ["check_oracle.py", "--job-dir", str(job),
                                      "--data-root", str(tmp_path), "--output", str(output)])

    assert check_oracle.main() == int(swapped)
    report = json.loads(output.read_text())
    assert report["task_identity"] == {"checked_tasks": 2, "matching_tasks": 0 if swapped else 2,
                                       "mismatched_tasks": 2 if swapped else 0}
    if swapped:
        assert report["completed_tasks"] == 0
        assert report["missing_samples"] == [case["sample_id"] for case in cases]
        assert all(failure["reason"] == "trial_case_identity_mismatch" for failure in report["failures"])
        assert len(report["failures"]) == 2
        assert report["reward_consistency"]["checked_tasks"] == 0
    else:
        assert report["completed_tasks"] == 2
        assert report["failures"] == []
        assert report["reward_consistency"]["matching_tasks"] == 2


def test_oracle_audit_rejects_a_recovery_that_hides_a_scored_exception(tmp_path, monkeypatch):
    case = {"sample_id": "reference_case", "benchmark": "vlm_reference", "primary_metric": "exact_match"}
    native = {"sample_id": case["sample_id"], "submission_valid": True, "exact_match": True}
    job, recovery = tmp_path / "job", tmp_path / "recovery"
    for folder in (job, recovery):
        verifier = folder / "trial" / "verifier"
        verifier.mkdir(parents=True)
        (folder / "result.json").write_text(json.dumps({"finished_at": "completed"}))
        (verifier / "native-metrics.json").write_text(json.dumps(native))
        (verifier.parent / "result.json").write_text(json.dumps({
            "task_name": "embodied-agent-arena/geoprobe-reference-case",
            "agent_info": {"name": "oracle"},
            "exception_info": {"exception_type": "AgentTimeoutError"} if folder == job else None,
            "verifier_result": {"rewards": encode_metrics(case, native)},
        }))
    output = tmp_path / "audit.json"
    monkeypatch.setattr(check_oracle, "load_cases", lambda _: [case])
    monkeypatch.setattr(sys, "argv", ["check_oracle.py", "--job-dir", str(job), "--recovery-job", str(recovery),
                                      "--data-root", str(tmp_path), "--output", str(output)])
    assert check_oracle.main() == 1
    report = json.loads(output.read_text())
    assert report["completed_tasks"] == 1
    assert report["missing_samples"] == []
    assert report["infrastructure_attempts"] == []
    assert report["failures"][0]["reason"] == "exception_with_recorded_reward"
