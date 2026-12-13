"""Offline checks for current, legacy and compact parity artifacts."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location(
    "parity", ROOT / "scripts/parity_aggregate.py"
)
parity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(parity)

TASK = "tabarena/tabarena-v01-363612-r0-f0"
REFERENCE = {363612: {"best_default_error": 1, "rf_default_error": 2}}


def score(path, side="harbor"):
    return parity.score_run(path, side, REFERENCE, [363612])


def test_legacy_and_current_harbor_results_match(tmp_path):
    trial = tmp_path / "trial"
    (trial / "verifier").mkdir(parents=True)
    record = {"task_name": TASK, "verifier_result": {"rewards": {"native_error": 4}}}
    result = trial / "result.json"
    result.write_text(json.dumps(record))
    legacy = score(tmp_path)
    assert legacy["mean_reward"] == 0.25
    assert legacy["mean_improvability"] == 75
    record["verifier_result"]["rewards"] = {"reward": 0.25}
    result.write_text(json.dumps(record))
    details = trial / "verifier/result.json"
    details.write_text(
        json.dumps({"status": "scored", "native_error": 4, "reward": 0.25})
    )
    assert score(tmp_path) == legacy
    details.write_text(
        json.dumps({"status": "scored", "native_error": 8, "reward": 0.25})
    )
    with pytest.raises(ValueError, match="Reward mismatch"):
        score(tmp_path)


@pytest.mark.parametrize("side", ["original", "harbor"])
def test_compact_runs_and_invalid_submissions(tmp_path, side):
    path = tmp_path / "run.json"
    path.write_text(json.dumps([{"task": TASK, "native_error": 0, "status": "scored"}]))
    assert score(path, side)["mean_reward"] == 1
    path.write_text(json.dumps([{"task": TASK, "status": "invalid_submission"}]))
    invalid = score(path, side)
    assert invalid["mean_reward"] == 0
    assert invalid["per_task"][363612]["native_error"] is None
    assert invalid["mean_improvability"] == 50


def test_incomplete_or_failed_trials_do_not_count_as_scores(tmp_path):
    path = tmp_path / "run.json"
    valid = {"task": TASK, "native_error": 1.0}
    for rows in (
        [],
        [valid, valid],
        [{"task": TASK, "status": "error"}],
        [dict(valid, exception="NotFoundError")],
        [{"task": TASK}],
    ):
        path.write_text(json.dumps(rows))
        with pytest.raises(ValueError):
            score(path)


def test_missing_verifier_reward_is_an_error(tmp_path):
    trial = tmp_path / "trial"
    trial.mkdir()
    (trial / "result.json").write_text(
        json.dumps({"task_name": TASK, "verifier_result": None})
    )
    with pytest.raises(ValueError, match="Missing verifier reward"):
        score(tmp_path)


def test_reported_means_and_sample_sem_match_run_arrays():
    experiment = json.loads((ROOT / "parity_experiment.json").read_text())[0]
    for metric in experiment["metrics"]:
        for side in ("original", "harbor"):
            runs = metric[f"{side}_runs"]
            assert len(runs) == experiment["number_of_runs"]
            assert parity.summarize(runs)["mean_sem"] == metric[side]
