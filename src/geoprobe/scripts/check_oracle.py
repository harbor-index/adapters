"""Audit a completed Harbor oracle job against all frozen reference annotations."""
import argparse
import json
import math
from pathlib import Path

from geoprobe.adapter import task_id
from geoprobe.metric import aggregate
from geoprobe.rewards import encode_metrics
from geoprobe.sources import ARENA_COMMIT, DATASET_COMMIT, HARBOR_COMMIT, load_cases


REWARD_REL_TOL = 1e-9
REWARD_ABS_TOL = 1e-12


def reward_discrepancies(expected: dict[str, float], actual: object) -> dict | None:
    if not isinstance(actual, dict):
        return {"reason": "missing_or_invalid_harbor_rewards"}

    missing = sorted(expected.keys() - actual.keys())
    unexpected = sorted(actual.keys() - expected.keys())
    mismatched = []
    for key in sorted(expected.keys() & actual.keys()):
        value = actual[key]
        if type(value) not in (int, float) or not math.isclose(
            value, expected[key], rel_tol=REWARD_REL_TOL, abs_tol=REWARD_ABS_TOL
        ):
            mismatched.append(key)
    if missing or unexpected or mismatched:
        return {"reason": "harbor_reward_mismatch", "missing_keys": missing,
                "unexpected_keys": unexpected, "mismatched_values": mismatched}
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--job-dir", type=Path, required=True)
    parser.add_argument("--recovery-job", type=Path, action="append", default=[], help="Infrastructure-only recovery job; original attempts remain recorded")
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    expected = {case["sample_id"]: case for case in load_cases(args.data_root)}
    expected_names = {f"embodied-agent-arena/geoprobe-{task_id(sample)}": sample for sample in expected}
    if len(expected_names) != len(expected):
        raise ValueError("Generated task names are not unique")
    jobs = [args.job_dir, *args.recovery_job]
    for job_dir in jobs:
        job = json.loads((job_dir / "result.json").read_text())
        assert job.get("finished_at"), f"Job is still running: {job_dir}"
    seen, failures, infrastructure, rewards = set(), [], [], []
    identity_checked = identity_matched = 0
    maximum_errors = {}
    for file in sorted(file for job_dir in jobs for file in job_dir.glob("*/result.json")):
        trial = json.loads(file.read_text())
        assert (trial.get("agent_info") or {}).get("name") == "oracle", "Only oracle jobs belong in this audit"
        if trial.get("exception_info"):
            exception = {"trial": file.parent.name, "job": str(file.parent.parent.resolve()),
                         "reason": trial["exception_info"]["exception_type"]}
            if (trial.get("verifier_result") or {}).get("rewards") is not None:
                failures.append({**exception, "exception_type": exception["reason"],
                                 "reason": "exception_with_recorded_reward", "task_name": trial.get("task_name")})
            else:
                infrastructure.append(exception)
            continue
        native = json.loads((file.parent / "verifier/native-metrics.json").read_text())
        sample = native.get("sample_id")
        name = trial.get("task_name")
        expected_sample = expected_names.get(name) if isinstance(name, str) else None
        identity_checked += 1
        if expected_sample is None or sample != expected_sample:
            failures.append({"reason": "trial_case_identity_mismatch", "task_name": name,
                             "sample": sample, "expected_sample": expected_sample})
            continue
        identity_matched += 1
        if sample in seen:
            failures.append({"reason": "duplicate_scored_sample", "task_name": name, "sample": sample})
            continue
        seen.add(sample)
        case = expected[sample]
        verifier_result = trial.get("verifier_result")
        actual = verifier_result.get("rewards") if isinstance(verifier_result, dict) else None
        discrepancies = reward_discrepancies(encode_metrics(case, native), actual)
        if discrepancies is not None:
            failures.append({"sample": sample, **discrepancies})
            rewards.append(None)
        else:
            rewards.append(actual)
        value = native.get(case["primary_metric"])
        optimal = value is True if case["primary_metric"] == "exact_match" else isinstance(value, (int, float)) and abs(value) <= 2e-6
        if not native.get("submission_valid") or not optimal:
            failures.append({"sample": sample, "metric": case["primary_metric"], "value": value})
        if case["primary_metric"] != "exact_match" and isinstance(value, (int, float)):
            key = case["benchmark"] + "." + case["primary_metric"]
            maximum_errors[key] = max(maximum_errors.get(key, 0), abs(value))
    missing = sorted(set(expected) - seen)
    matching = sum(row is not None for row in rewards)
    report = {"scope": "Harbor Docker oracle replay; native primary-metric optimum, not model parity",
              "arena_commit": ARENA_COMMIT, "dataset_commit": DATASET_COMMIT, "harbor_commit": HARBOR_COMMIT,
              "expected_tasks": len(expected), "completed_tasks": len(seen), "failures": failures,
              "infrastructure_attempts": infrastructure, "aggregated_native_metrics": aggregate(rewards),
              "task_identity": {"checked_tasks": identity_checked, "matching_tasks": identity_matched,
                                "mismatched_tasks": identity_checked - identity_matched},
              "reward_consistency": {"checked_tasks": len(rewards), "matching_tasks": matching,
                                     "mismatched_tasks": len(rewards) - matching,
                                     "relative_tolerance": REWARD_REL_TOL, "absolute_tolerance": REWARD_ABS_TOL},
              "missing_samples": missing, "maximum_native_error_by_protocol": maximum_errors,
              "model_api_calls": 0, "source_jobs": [str(job.resolve()) for job in jobs]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ["expected_tasks", "completed_tasks", "failures",
                                                  "missing_samples", "task_identity", "reward_consistency"]}))
    return 1 if failures or missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
