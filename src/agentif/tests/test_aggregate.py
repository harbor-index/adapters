"""agentif-aggregate: pooled metrics, Harbor's own validity record, and exact task membership.

Trials are real Harbor 0.27.0 result.json files (tests/fixtures) with real verifier output, so the
checks run against what Harbor writes rather than placeholders.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from harbor.agents.installed.base import (
    AgentAuthenticationError,
    ApiUsageLimitError,
    NonZeroAgentExitCodeError,
)
from harbor.trial.errors import AgentTimeoutError, VerifierTimeoutError
from harbor.verifier.verifier import RewardFileNotFoundError
from harbor_fixtures import make_trial
from test_negative_controls import ORACLES, verify

from agentif.adapter import split_task_ids
from agentif.aggregate import MAX_CONSECUTIVE_FAILURES, load_evaluation_module, summarize

THREE = ["agentif-160", "agentif-225", "agentif-401"]


@pytest.fixture
def runs(tasks_dir, tmp_path):
    return {
        "agentif-160": verify(tasks_dir, "agentif-160", ORACLES["agentif-160"]["response"], tmp_path),
        "agentif-401": verify(tasks_dir, "agentif-401", "0 0", tmp_path),  # 1 of 2 constraints
        "agentif-225": verify(tasks_dir, "agentif-225", ORACLES["agentif-225"]["response"], tmp_path),
    }


def good_job(tmp_path, runs):
    job = tmp_path / "job"
    for task_id, run in runs.items():
        make_trial(job, task_id, run)
    return job


def test_pooled_metrics_and_harbor_mean_are_separate(tmp_path, runs):
    summary = summarize(good_job(tmp_path, runs), THREE)
    assert summary["complete"], summary["incomplete_reasons"]
    pooled = summary["official_pooled"]
    # CSR is pooled over constraints (3 of 4), not averaged per task (which would give 5/6).
    assert (pooled["CSR"]["correct"], pooled["CSR"]["total"]) == (3, 4)
    assert (pooled["ISR"]["correct"], pooled["ISR"]["total"]) == (2, 3)
    assert summary["harbor_task_mean_reward"] == 2 / 3
    expected = load_evaluation_module().compute_accuracy([r["record"]["result"] for r in runs.values()])
    assert pooled["CSR"] == expected["CSR"] and pooled["ISR"] == expected["ISR"]


def test_agent_timeout_with_valid_reward_is_scored_and_reported(tmp_path, runs):
    """AnasBedr's reproduction. Harbor grades AgentTimeoutError with a valid reward, like upstream
    scores whatever reply was saved, so it stays in the score but is listed on its own."""
    job = good_job(tmp_path, {k: v for k, v in runs.items() if k != "agentif-160"})
    make_trial(job, "agentif-160", runs["agentif-160"], exception=AgentTimeoutError("agent timed out"))
    summary = summarize(job, THREE)
    assert summary["complete"] and summary["scored_tasks"] == 3
    (flagged,) = summary["scored_with_exceptions"]
    assert flagged["task"] == "agentif-160" and flagged["exceptions"][0]["type"] == "AgentTimeoutError"


@pytest.mark.parametrize(
    "exception",
    [
        AgentAuthenticationError("401 unauthorized"),
        ApiUsageLimitError("402 insufficient balance"),
        VerifierTimeoutError("Verifier execution timed out after 300.0 seconds"),
        RewardFileNotFoundError("no reward file"),
    ],
    ids=lambda e: type(e).__name__,
)
def test_exception_without_valid_reward_is_never_scored(tmp_path, runs, exception):
    """Even with a scored verifier record and reward.json on disk, Harbor's policy decides."""
    job = good_job(tmp_path, {k: v for k, v in runs.items() if k != "agentif-160"})
    make_trial(job, "agentif-160", runs["agentif-160"], exception=exception)
    summary = summarize(job, THREE)
    assert not summary["complete"] and summary["scored_tasks"] == 2
    (problem,) = summary["problem_trials"]
    assert problem["kind"] == "invalid" and problem["exceptions"][0]["type"] == type(exception).__name__
    assert summary["official_pooled"]["ISR"]["total"] == 2


def test_missing_oracle_is_invalid_even_where_empty_passes(tasks_dir, tmp_path):
    """RuokeZhang item 1: agentif-168 accepts the empty reply, but a missing oracle never passes."""
    run = verify(tasks_dir, "agentif-168", None, tmp_path, oracle_missing=True)
    assert run["exit"] == 3 and run["reward"] is None and run["record"]["status"] == "oracle_missing"
    job = tmp_path / "job"
    make_trial(
        job, "agentif-168", run, exception=NonZeroAgentExitCodeError("Oracle solution exited with code 1")
    )
    summary = summarize(job, ["agentif-168"])
    assert not summary["complete"] and summary["scored_tasks"] == 0
    assert summary["problem_trials"][0]["verifier_status"] == "oracle_missing"


@pytest.mark.parametrize(
    "case, kind",
    [
        ("no_result", "unfinished"),
        ("not_finished", "unfinished"),
        ("bad_json", "malformed"),
        ("no_verifier_record", "malformed"),
        ("other_task_in_result", "mismatched"),
        ("tampered_reward", "mismatched"),
        ("tampered_record", "mismatched"),
        ("status_not_scored", "mismatched"),
    ],
)
def test_each_kind_of_broken_trial_is_named(tmp_path, runs, case, kind):
    job = good_job(tmp_path, {k: v for k, v in runs.items() if k != "agentif-160"})
    run = json.loads(json.dumps(runs["agentif-160"]))
    kwargs = {}
    if case == "not_finished":
        kwargs["finished"] = False
    if case == "no_verifier_record":
        run["record"] = None
    if case == "other_task_in_result":
        kwargs["result_task"] = "agentif-401"
    if case == "tampered_reward":
        kwargs["rewards"] = {**run["reward"], "reward": 0}
    if case == "tampered_record":
        run["record"]["result"]["constraints"][0]["score"] = False
    if case == "status_not_scored":
        run["record"]["status"] = "judge_error"
    trial = make_trial(job, "agentif-160", run, **kwargs)
    if case == "no_result":
        (trial / "result.json").unlink()
    if case == "bad_json":
        (trial / "result.json").write_text("{not json")
    summary = summarize(job, THREE)
    assert not summary["complete"]
    kinds = [p["kind"] for p in summary["problem_trials"]]
    assert kind in kinds, summary["problem_trials"]


def test_missing_duplicated_and_unexpected_tasks(tmp_path, runs, tasks_dir):
    job = good_job(tmp_path, {k: v for k, v in runs.items() if k != "agentif-225"})
    s = summarize(job, THREE)
    assert not s["complete"] and s["missing_tasks"] == ["agentif-225"]

    make_trial(job, "agentif-225", runs["agentif-225"])
    make_trial(job, "agentif-225", runs["agentif-225"], suffix="b")
    s = summarize(job, THREE)
    assert not s["complete"] and s["duplicated_tasks"] == ["agentif-225"]
    assert s["scored_tasks"] == 2  # neither duplicate is pooled

    (job / "agentif-225__b").rename(tmp_path / "moved")
    extra = verify(tasks_dir, "agentif-381", ORACLES["agentif-381"]["response"], tmp_path)
    make_trial(job, "agentif-381", extra)
    s = summarize(job, THREE)
    assert not s["complete"] and s["unexpected_trials"] == ["agentif-381__a"]
    assert s["official_pooled"]["ISR"]["total"] == 3  # the extra task is not pooled


def test_parity_membership_is_exact(tmp_path, tasks_dir):
    """A parity job must contain exactly the 50 parity tasks: 49 is incomplete."""
    parity = split_task_ids("parity")
    job = tmp_path / "job"
    for task_id in parity[:-1]:
        make_trial(job, task_id, {"record": None, "reward": None}, exception=RewardFileNotFoundError("x"))
    s = summarize(job, parity)
    assert s["expected_tasks"] == 50 and s["missing_tasks"] == [parity[-1]]
    assert not s["complete"]


def test_upstream_consecutive_failure_abort_applies_per_job(tmp_path):
    """Upstream aborts a run after 8 consecutive failed predictions (scored as "" otherwise).
    The same rule makes a Harbor job incomplete, counted per job in the order agents finished."""
    ids = split_task_ids("parity")[:10]

    def job_with(pattern, name):
        job = tmp_path / name
        # Written out of order on disk; the streak follows agent finish times.
        for n in reversed(range(len(ids))):
            prediction = {"mode": "thinking", "request": {"llm_backbone": "m"}}
            if pattern[n]:
                prediction.update(prediction_failed="Error code: 500", fatal=None)
            make_trial(
                job,
                ids[n],
                None,
                rewards=None,
                exception=RewardFileNotFoundError("x"),
                agent="agentif-direct",
                prediction=prediction,
                order=n,
            )
        return summarize(job, ids)

    seven = job_with([True] * 7 + [False] * 3, "seven")
    assert seven["longest_prediction_failure_streak"] == 7 and seven["prediction_failures"] == 7
    assert not any("consecutive" in r for r in seven["incomplete_reasons"])
    eight = job_with([True] * MAX_CONSECUTIVE_FAILURES + [False] * 2, "eight")
    assert eight["longest_prediction_failure_streak"] == 8
    assert any("consecutive" in r for r in eight["incomplete_reasons"])
    broken = job_with([True] * 4 + [False] + [True] * 5, "broken")
    assert broken["longest_prediction_failure_streak"] == 5 and broken["prediction_failures"] == 9


def test_mixed_agent_configs_in_one_job_are_incomplete(tmp_path, runs):
    job = tmp_path / "job"
    for n, (task_id, run) in enumerate(runs.items()):
        mode = "thinking" if n else "non_thinking"
        make_trial(
            job, task_id, run, agent="agentif-direct", prediction={"mode": mode, "request": {}}, order=n
        )
    s = summarize(job, THREE)
    assert not s["complete"] and any("different agent" in r for r in s["incomplete_reasons"])


def test_cli_exit_status(tmp_path, runs):
    job = good_job(tmp_path, runs)
    cmd = [sys.executable, "-m", "agentif.aggregate", str(job), "--task-ids", *THREE]
    assert subprocess.run(cmd, capture_output=True, text=True, check=False).returncode == 0
    out = subprocess.run([*cmd[:4], "--split", "parity"], capture_output=True, text=True, check=False)
    assert out.returncode == 1 and "INCOMPLETE" in out.stdout
