"""agentif-aggregate: official pooled metrics vs Harbor's task mean, and error accounting."""

from __future__ import annotations

import json
import shutil

from test_negative_controls import ORACLES, verify

from agentif.aggregate import load_evaluation_module, summarize


def make_trial(job, name, run):
    trial = job / name
    (trial / "verifier").mkdir(parents=True)
    (trial / "result.json").write_text("{}")
    if run["record"] is not None:
        (trial / "verifier" / "agentif_result.json").write_text(json.dumps(run["record"]))
    if run["reward"] is not None:
        (trial / "verifier" / "reward.json").write_text(json.dumps(run["reward"]))


def test_pooled_metrics_and_errors_are_reported_separately(tasks_dir, tmp_path):
    job = tmp_path / "job"
    runs = {
        "agentif-160__a": verify(tasks_dir, "agentif-160", ORACLES["agentif-160"]["response"], tmp_path),
        "agentif-401__a": verify(tasks_dir, "agentif-401", "0 0", tmp_path),  # 1 of 2 constraints
        "agentif-225__a": verify(tasks_dir, "agentif-225", ORACLES["agentif-225"]["response"], tmp_path),
    }
    for name, run in runs.items():
        make_trial(job, name, run)

    summary = summarize(job, expected=3)
    assert summary["complete"] and summary["errored_trials"] == []
    pooled = summary["official_pooled"]
    # CSR is pooled over constraints (3 of 4), not averaged per task (which would give 5/6).
    assert (pooled["CSR"]["correct"], pooled["CSR"]["total"]) == (3, 4)
    assert (pooled["ISR"]["correct"], pooled["ISR"]["total"]) == (2, 3)
    assert summary["harbor_task_mean_reward"] == 2 / 3
    expected = load_evaluation_module().compute_accuracy([r["record"]["result"] for r in runs.values()])
    assert pooled["CSR"] == expected["CSR"] and pooled["ISR"] == expected["ISR"]

    # A judge-key error is listed, never scored, and makes the job incomplete.
    make_trial(job, "agentif-000__a", verify(tasks_dir, "agentif-000", "x", tmp_path, api_key=""))
    summary = summarize(job, expected=4)
    assert not summary["complete"]
    assert summary["scored_tasks"] == 3
    assert [e["status"] for e in summary["errored_trials"]] == ["judge_key_missing"]

    # A trial with no verifier output at all (e.g. an agent crash) is also an error.
    shutil.rmtree(job / "agentif-000__a" / "verifier")
    (job / "agentif-000__a" / "verifier").mkdir()
    assert summarize(job, expected=4)["errored_trials"][0]["status"] == "no_verifier_result"
