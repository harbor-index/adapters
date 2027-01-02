import json

import pytest

from parity.compare import METRICS, check_pair, summarize, validate


def test_statistics():
    first = {
        "original": dict.fromkeys(METRICS, 0.2),
        "harbor": dict.fromkeys(METRICS, 0.4),
        "request_set_sha256": "example",
        "snapshots": ["fixed"],
    }
    second = {
        **first,
        "original": dict.fromkeys(METRICS, 0.4),
        "harbor": dict.fromkeys(METRICS, 0.6),
    }
    assert "piece_accuracy" not in summarize([first])
    result = summarize([first, second])
    for k in METRICS:
        assert result[k]["ranges_overlap"]
        assert result[k]["paired_run_mse"] == pytest.approx(0.04)
        assert result[k]["original"]["mean"] == pytest.approx(0.3)
        assert result[k]["original"]["sem"] == pytest.approx(0.1)
    assert not summarize([first, first])["exact_match"]["ranges_overlap"]
    with pytest.raises(ValueError, match="snapshot"):
        summarize([first, {**second, "snapshots": ["changed"]}])
    with pytest.raises(ValueError, match="Request"):
        summarize([first, {**second, "request_set_sha256": "other"}])


def test_trial_integrity(tmp_path):
    job = tmp_path / "job"
    path = job / "trial"
    (path / "agent").mkdir(parents=True)
    (path / "verifier").mkdir()
    uid = "grid_4x4/example"
    name = "jigshape/g04-0001"
    raw = tmp_path / "predictions.jsonl"
    meta = {
        "model": "request",
        "served_model": "snapshot",
        "failed_call": False,
        "payload_sha256": "digest",
        "finish_reason": "stop",
    }
    metrics = {
        "piece_accuracy": 0.75,
        "exact_match": 0,
        "shape_compatibility": 0.5,
        "adjacency_accuracy": 0.25,
        "valid_grid": True,
    }
    raw.write_text(json.dumps({**meta, "id": uid, "metrics": metrics}) + "\n")
    args = raw, job, {name: uid}, "request"
    with pytest.raises(ValueError, match="Incomplete"):
        check_pair(*args)
    (path / "result.json").write_text(
        json.dumps(
            {
                "task_name": name,
                "exception_info": None,
                "reward_valid": True,
                "verifier_result": {"rewards": {"reward": 0.75}},
            }
        )
    )
    log = path / "agent/request.json"
    log.write_text(json.dumps(meta))
    scores = path / "verifier/metrics.json"
    scores.write_text(json.dumps(metrics))
    pair = check_pair(*args)
    assert pair["original"] == pair["harbor"]
    assert pair["per_grid"]["grid_4x4"]["size"] == 1
    assert not any(pair["disagreements"].values())
    scores.write_text(json.dumps({**metrics, "piece_accuracy": 0.5}))
    with pytest.raises(ValueError, match="reward mismatch"):
        check_pair(*args)
    scores.write_text(json.dumps(metrics))
    for k in ("payload_sha256", "served_model"):
        log.write_text(json.dumps({**meta, k: "different"}))
        with pytest.raises(ValueError, match=k):
            check_pair(*args)
    raw.write_text(raw.read_text() * 2)
    with pytest.raises(ValueError, match="Duplicate"):
        check_pair(*args)


@pytest.mark.parametrize(
    "change",
    [
        {"piece_accuracy": -0.1},
        {"exact_match": 1},
        {"shape_compatibility": float("nan")},
        {"valid_grid": "false"},
    ],
)
def test_invalid_metric(change):
    with pytest.raises(ValueError):
        validate({**dict.fromkeys(METRICS, 0), "valid_grid": False, **change})
