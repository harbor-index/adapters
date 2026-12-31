import json
import sys

import pytest

from geoprobe.metric import audit_job
from geoprobe.public_runner import main as run_public
from geoprobe.rewards import encode_metrics
from scripts.run_native_parity import cost


@pytest.mark.parametrize("provider_available", [False, None, True])
def test_paid_cost_requires_provider_reported_usage(provider_available):
    report = {"llm_usage": {"all_transport_usage_known": True, "cost_available": True,
                            "provider_usage_available": provider_available, "accumulated_cost": 0.01}}
    if provider_available is True:
        assert cost(report, False) == 0.01
    else:
        with pytest.raises(RuntimeError, match="Usage or cost is unavailable"):
            cost(report, False)
    assert cost(report, True) == 0.0


def test_live_public_runner_rejects_auto_sandbox_before_loading_runtime(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["run_public.py", "--model", "example", "--repl-sandbox", "auto"])
    with pytest.raises(SystemExit) as error:
        run_public()
    assert error.value.code == 2


def test_job_audit_distinguishes_scored_invalid_submissions_from_exceptions(tmp_path):
    case = {"benchmark": "vlm_reference"}
    good = encode_metrics(case, {"submission_valid": True, "exact_match": True})
    invalid = encode_metrics(case, {"submission_valid": False})
    job = tmp_path / "job"
    job.mkdir()
    (job / "result.json").write_text(json.dumps({"finished_at": "completed", "n_total_trials": 4}))
    for i, (reward, exception) in enumerate([
        (good, None), (invalid, None), (invalid, {"exception_type": "NativeInfrastructureError"}),
        (None, {"exception_type": "NativeInfrastructureError"}),
    ]):
        trial = job / f"trial-{i}"
        trial.mkdir()
        (trial / "result.json").write_text(json.dumps({"finished_at": "completed", "task_name": str(i),
            "verifier_result": {"rewards": reward}, "exception_info": exception}))
    report = audit_job(job)
    assert not report["complete"]
    assert [row["status"] for row in report["attempts"]] == [
        "scored", "scored", "exception_with_reward", "exception_without_reward"]
    assert report["aggregated_native_metrics"]["recorded_cases"] == 2
    assert report["aggregated_native_metrics"]["missing_trials"] == 2
    assert report["aggregated_native_metrics"]["vlm_reference__valid_fraction"] == 0.5
