"""Tests for task selection, reuse of existing task folders, parity scoring and the
parity runner's failure classification.

They run on a small synthetic release (the pinned checksums are patched to match it),
so no download is needed. The last test checks the frozen parity list against the
real pinned data and is skipped when that data is not cached.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from cavebench import adapter as A
from cavebench import parity_score as P

LABELS = ["Up", "Down", "Left"]


def _question(scene: int, paper_scene: str, sample: int, k: int) -> dict:
    sample_id = f"sample_{sample:04d}"
    return {
        "id": f"scene_{scene:02d}/{sample_id}/k{k}",
        "scene": scene,
        "paper_scene": paper_scene,
        "domain": "Dynamics",
        "title": "Test apparatus",
        "sample_id": sample_id,
        "k": k,
        "prompt": f"Infer exactly {k} hidden events. Answer with JSON.",
        "images": [f"media/{paper_scene}/{sample_id}/F{i}.png" for i in range(k + 1)],
        "allowed_labels": LABELS,
        "candidates": [[label] for label in LABELS],
    }


@pytest.fixture
def release(tmp_path, monkeypatch):
    """Two apparatus x two episodes x k = 1..2 (8 questions)."""
    questions = [
        _question(scene, paper, sample, k)
        for scene, paper in ((1, "S01"), (2, "S02"))
        for sample in (1, 2)
        for k in (1, 2)
    ]
    labels = [{"id": q["id"], "operations": [["Up"]] * q["k"]} for q in questions]
    manifest = [{"scene": p, "sha256": "0" * 64, "bytes": 1} for p in ("S01", "S02")]
    src = tmp_path / "source"
    src.mkdir()
    (src / "questions.jsonl").write_text("".join(json.dumps(q) + "\n" for q in questions))
    (src / "labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in labels))
    (src / "test_frames_manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(
        A, "SOURCE_FILES", {name: A.sha256_file(src / name) for name in A.SOURCE_FILES}
    )
    monkeypatch.setattr(A, "EXPECTED_TASKS", len(questions))
    frozen = tmp_path / "parity_ids.txt"
    frozen.write_text("".join(f"{i}\n" for i in sorted(A.parity_ids(questions))))
    monkeypatch.setattr(A, "PARITY_IDS_FILE", frozen)
    return src, questions


def _run(src, out, **kwargs):
    adapter = A.CaveBenchAdapter(out, source_dir=src, **kwargs)
    return adapter, adapter.run()


def test_generates_all_and_reports_counts(release, tmp_path, capsys):
    src, questions = release
    _, outcome = _run(src, tmp_path / "out")
    assert len(outcome["written"]) == len(questions)
    assert "8 written, 0 replaced, 0 already up to date" in capsys.readouterr().out
    assert not list((tmp_path / "out").glob(".cavebench-staging-*"))


def test_task_ids_accept_both_forms(release, tmp_path):
    src, _ = release
    adapter, outcome = _run(src, tmp_path / "out", task_ids=["s01-sample-0001-k2", "scene_02/sample_0002/k1"])
    assert sorted(outcome["written"]) == ["s01-sample-0001-k2", "s02-sample-0002-k1"]
    assert sorted(adapter.selected_ids) == ["scene_01/sample_0001/k2", "scene_02/sample_0002/k1"]


@pytest.mark.parametrize(
    "task_ids, message",
    [
        (["s01-sample-0001-k2", "s01-sampel-0001-k2"], "s01-sampel-0001-k2: unknown task ID"),
        (["s01-sample-0001-k2", "scene_01/sample_0001/k2"], "requested twice"),
        (["s01-sample-0001-k2", "s01-sample-0001-k2"], "requested twice"),
    ],
)
def test_task_ids_fail_closed(release, tmp_path, task_ids, message):
    src, _ = release
    with pytest.raises(ValueError, match=message):
        _run(src, tmp_path / "out", task_ids=task_ids)
    assert not (tmp_path / "out").exists()


def test_task_id_outside_parity_split(release, tmp_path):
    src, questions = release
    keep = A.parity_ids(questions)
    outside = next(A.task_dir_name(q) for q in questions if q["id"] not in keep)
    with pytest.raises(ValueError, match=f"{outside}: not in the parity split"):
        _run(src, tmp_path / "out", split="parity", task_ids=[outside])


def test_parity_split_checks_frozen_list(release, tmp_path):
    src, questions = release
    _, outcome = _run(src, tmp_path / "out", split="parity")
    assert len(outcome["written"]) == 4  # one per (apparatus, k)
    A.PARITY_IDS_FILE.write_text(A.PARITY_IDS_FILE.read_text().splitlines()[0] + "\n")
    with pytest.raises(ValueError, match="no longer matches the frozen list"):
        _run(src, tmp_path / "out2", split="parity")


def test_existing_folders_reused_only_if_identical(release, tmp_path, capsys):
    src, _ = release
    out = tmp_path / "out"
    _run(src, out)
    capsys.readouterr()

    _, outcome = _run(src, out)
    assert len(outcome["unchanged"]) == 8 and not outcome["written"]
    assert "0 written, 0 replaced, 8 already up to date" in capsys.readouterr().out

    stale = out / "s01-sample-0001-k1" / "tests" / "expected.json"
    stale.write_text("{}")
    with pytest.raises(ValueError, match=r"1 existing task folder\(s\).*s01-sample-0001-k1.*--overwrite"):
        _run(src, out)
    assert stale.read_text() == "{}"  # nothing written on failure

    _, outcome = _run(src, out, overwrite=True)
    assert outcome["replaced"] == ["s01-sample-0001-k1"] and len(outcome["unchanged"]) == 7
    assert json.loads(stale.read_text())["id"] == "scene_01/sample_0001/k1"


def test_extra_file_makes_folder_stale(release, tmp_path):
    src, _ = release
    out = tmp_path / "out"
    _run(src, out)
    (out / "s02-sample-0002-k2" / "solution" / "notes.txt").write_text("leftover")
    (out / "s02-sample-0002-k1" / "tests" / "__pycache__").mkdir()  # caches are ignored
    with pytest.raises(ValueError, match="s02-sample-0002-k2"):
        _run(src, out)


def _expected(src):
    return P.load_expected(src)


def test_original_scoring_and_coverage(release, tmp_path):
    src, questions = release
    expected = _expected(src)
    wanted = [questions[0]["id"], questions[1]["id"]]
    preds = tmp_path / "preds.jsonl"
    rows = [
        {"id": wanted[0], "response": json.dumps({"operations": [["Up"]]})},
        {"id": wanted[1], "response": "", "outcome": "no_legal_answer",
         "error": f"RuntimeError: {wanted[1]}: finalization_still_missing_or_invalid"},
    ]
    preds.write_text("".join(json.dumps(r) + "\n" for r in rows))
    results = P.score_original(preds, wanted, expected)
    assert results[wanted[0]]["reward"] == 1.0 and results[wanted[1]]["reward"] == 0.0
    summary = P.summarize(results, expected)
    assert summary["exact_match"] == 50.0 and summary["exact_match_by_k"] == {"k1": 100.0, "k2": 0.0}

    with pytest.raises(P.CoverageError, match="1 missing"):
        P.score_original(preds, wanted + [questions[2]["id"]], expected)
    preds.write_text("".join(json.dumps(r) + "\n" for r in rows + rows[:1]))
    with pytest.raises(P.CoverageError, match="1 duplicated"):
        P.score_original(preds, wanted, expected)


def test_original_rejects_unscored_failures(release, tmp_path):
    src, questions = release
    wanted = [questions[0]["id"]]
    preds = tmp_path / "preds.jsonl"
    # A row from the old run.py, which wrote infrastructure failures as empty responses.
    preds.write_text(json.dumps({"id": wanted[0], "response": "", "error": "RuntimeError: HTTP 500"}) + "\n")
    with pytest.raises(ValueError, match="not a scored outcome"):
        P.score_original(preds, wanted, _expected(src))


def _trial(job: Path, name: str, answer: str | None, rewards: dict | None,
           reward_valid: bool | None = None, exception: str | None = None):
    trial = job / f"{name}__abc"
    (trial / "artifacts" / "workspace").mkdir(parents=True)
    if answer is not None:
        (trial / "artifacts" / "workspace" / "answer.json").write_text(answer)
    result = {
        "task_name": f"cavebench/{name}",
        "verifier_result": {"rewards": rewards} if rewards else None,
        "exception_info": {"exception_type": exception} if exception else None,
        "reward_valid": bool(rewards) and not exception if reward_valid is None else reward_valid,
    }
    (trial / "result.json").write_text(json.dumps(result))


def test_harbor_scoring_checks_rewards(release, tmp_path):
    src, questions = release
    expected = _expected(src)
    q = questions[0]
    name, wanted = A.task_dir_name(q), [q["id"]]
    good = {"reward": 1.0, "event_accuracy": 1.0, "format_valid": 1.0}

    job = tmp_path / "job1"
    _trial(job, name, json.dumps({"operations": [["Up"]]}), good)
    assert P.score_harbor(job, wanted, expected)[q["id"]] == good

    job = tmp_path / "job2"
    _trial(job, name, json.dumps({"operations": [["Down"]]}), good)  # verifier disagrees with rescoring
    with pytest.raises(ValueError, match="differs from rescoring"):
        P.score_harbor(job, wanted, expected)


@pytest.mark.parametrize(
    "rewards, reward_valid, exception, reason",
    [
        (None, None, None, "no verifier reward"),
        # A reward Harbor marked invalid, even though it matches the rescored answer.
        ({"reward": 0.0, "event_accuracy": 0.0, "format_valid": 0.0}, False, None, "reward marked invalid"),
        # The parity agent's "no measurement": graded, but the reward is invalid.
        ({"reward": 0.0, "event_accuracy": 0.0, "format_valid": 0.0}, False, "ApiError", "ApiError"),
        # Any exception disqualifies a parity trial, even with a valid reward.
        ({"reward": 0.0, "event_accuracy": 0.0, "format_valid": 0.0}, True, "AgentTimeoutError", "AgentTimeoutError"),
    ],
)
def test_harbor_trials_without_a_measurement_fail(release, tmp_path, rewards, reward_valid, exception, reason):
    src, questions = release
    q = questions[0]
    job = tmp_path / "job"
    _trial(job, A.task_dir_name(q), None, rewards, reward_valid, exception)
    with pytest.raises(ValueError, match=rf"1 trial\(s\) are not measurements: .*\({reason}\).*never counted"):
        P.score_harbor(job, [q["id"]], _expected(src))


def _runner():
    path = Path(__file__).resolve().parents[1] / "run_cavebench_llm.py"
    spec = importlib.util.spec_from_file_location("run_cavebench_llm", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stage(stage, reason, action="hold", status=200, finish="stop", completed=True, **extra):
    return {"stage": stage, "http_status": status, "decision": {"action": action, "reason": reason},
            "finish_reason": finish, "http_stream_completed": completed, "error_type": None,
            "provider_error": False, **extra}


NO_ANSWER = [_stage("primary", "ended_without_legal_answer", "close_then_finalize"),
             _stage("finalization", "finalization_still_missing_or_invalid")]


@pytest.mark.parametrize(
    "stages, scored",
    [
        (NO_ANSWER, True),
        ([_stage("primary", "output_limit", "close_then_finalize", finish=None, completed=False),
          NO_ANSWER[1]], True),
        ([NO_ANSWER[0]], False),  # no answer-completion request
        ([_stage("primary", "http_500", status=500)], False),
        ([_stage("primary", "model_identity_mismatch")], False),
        ([_stage("primary", "transport_or_provider_failure", "close_then_finalize"), NO_ANSWER[1]], False),
        ([_stage("primary", "ended_without_legal_answer", "close_then_finalize", finish=None),
          NO_ANSWER[1]], False),  # cut-off primary stream
        ([NO_ANSWER[0], _stage("finalization", "finalization_still_missing_or_invalid",
                               finish=None, completed=False)], False),  # cut-off completion
        ([NO_ANSWER[0], _stage("finalization", "finalization_still_missing_or_invalid",
                               error_type="WorkerExited")], False),
        ([NO_ANSWER[0], _stage("finalization", "finalization_still_missing_or_invalid",
                               provider_error=True)], False),
        ([NO_ANSWER[0], _stage("finalization", "finalization_model_identity_mismatch")], False),
    ],
)
def test_runner_scores_only_a_completed_protocol(stages, scored):
    assert _runner().no_legal_answer(stages) is scored


def test_frozen_parity_list_matches_pinned_data():
    questions_path = A.CACHE_DIR / "questions.jsonl"
    if not questions_path.is_file():
        pytest.skip("pinned CaveBench data not cached")
    questions = A.read_jsonl(questions_path)
    frozen = A.read_id_list(A.PARITY_IDS_FILE)
    assert len(frozen) == len(set(frozen)) == 118
    assert set(frozen) == A.parity_ids(questions)
