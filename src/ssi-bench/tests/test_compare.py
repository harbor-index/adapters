import json

import pytest

from parity.compare import check_pair, summarize


def test_ranges_and_sem():
    first = {
        "original": 0.4,
        "harbor": 0.5,
        "snapshots": ["fixed"],
        "original_pairwise": 0.6,
        "harbor_pairwise": 0.7,
        "request_set_sha256": "same",
    }
    second = {
        "original": 0.5,
        "harbor": 0.7,
        "snapshots": ["fixed"],
        "original_pairwise": 0.6,
        "harbor_pairwise": 0.7,
        "request_set_sha256": "same",
    }
    assert "ranges_overlap" not in summarize([first])
    stats = summarize([first, second])
    assert stats["ranges_overlap"]
    assert not stats["ranges_overlap_pairwise"]
    assert stats["paired_run_mse_pairwise"] == pytest.approx(0.01)
    assert stats["original"]["sem"] == pytest.approx(0.05)
    assert stats["harbor"]["mean"] == pytest.approx(0.6)
    assert not summarize([first, {**second, "original": 0.49}])["ranges_overlap"]
    with pytest.raises(ValueError, match="snapshots"):
        summarize([first, {**second, "snapshots": ["new"]}])


def test_incomplete_and_mismatched_requests(tmp_path):
    trial = tmp_path / "job/trial"
    (trial / "agent").mkdir(parents=True)
    raw = tmp_path / "raw.jsonl"
    record = {
        "failed_call": False,
        "served_model": "fixed",
        "model": "requested",
        "payload_sha256": "digest",
    }
    row = (
        json.dumps(
            {**record, "id": "1", "correct": True, "pairwise": 1.0, "task": "area"}
        )
        + "\n"
    )
    raw.write_text(row)
    args = (raw, trial.parent, {"ssi-bench/ssi-0001": "1"}, "requested")
    with pytest.raises(ValueError, match="Incomplete"):
        check_pair(*args)
    (trial / "result.json").write_text(
        json.dumps(
            {
                "task_name": "ssi-bench/ssi-0001",
                "reward_valid": True,
                "exception_info": None,
                "verifier_result": {"rewards": {"reward": 0.0}},
            }
        )
    )
    (trial / "verifier").mkdir()
    (trial / "verifier/pairwise.json").write_text(
        json.dumps({"pairwise_accuracy": 1 / 3})
    )
    log = trial / "agent/request.json"
    log.write_text(json.dumps(record))
    pair = check_pair(*args)
    assert pair["disagreements"] == 1
    assert pair["harbor_pairwise"] == pytest.approx(1 / 3)
    assert pair["by_task"]["area"] == {"size": 1, "original": 1, "harbor": 0}
    assert pair["length_limited"] == {"original": 0, "harbor": 0}
    log.write_text(json.dumps({**record, "finish_reason": "length"}))
    assert check_pair(*args)["length_limited"] == {"original": 0, "harbor": 1}
    log.write_text(json.dumps({**record, "payload_sha256": "different"}))
    with pytest.raises(ValueError, match="payload_sha256"):
        check_pair(*args)
    raw.write_text(row * 2)
    with pytest.raises(ValueError, match="Duplicate"):
        check_pair(*args)


def test_changed_prompts_between_pairs():
    first = {"snapshots": ["fixed"], "request_set_sha256": "first"}
    with pytest.raises(ValueError, match="changed between runs"):
        summarize([first, {**first, "request_set_sha256": "second"}])
