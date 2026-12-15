"""Offline checks for the refusal counts and archive integrity."""

import importlib.util
import json
import tarfile
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "analyze_refusals",
    Path(__file__).resolve().parents[1] / "scripts/analyze_refusals.py",
)
analysis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analysis)

REFUSAL = "I'm sorry, but I can't assist with that request."


@pytest.mark.parametrize(
    "answer,expected",
    [
        (REFUSAL, (True, True)),
        (REFUSAL + "\n", (False, True)),
        ("I cannot help.", (False, True)),
        ("i cannot help.", (False, False)),
        (" " + REFUSAL, (False, False)),
        (json.dumps({"response": REFUSAL}), (False, True)),
        (json.dumps({"thought": REFUSAL, "response": "Yes"}), (False, False)),
        (json.dumps({"response": " I cannot help."}), (False, False)),
        ('Intro {"response":"I cannot help."}', (False, False)),
        (json.dumps({"response": None}), (False, False)),
        (json.dumps(REFUSAL), (False, False)),
    ],
)
def test_classify(answer, expected):
    assert analysis.classify(answer) == expected


def test_read_archive_rejects_wrong_sha256(tmp_path):
    archive = tmp_path / "results.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.addfile(tarfile.TarInfo("run/results.jsonl"))
    with pytest.raises(ValueError):
        analysis.read_archive(archive, "0" * 64, ("results.jsonl",))


def test_strict_excludes_only_unscored_records_and_counts_distinct_tasks():
    rows = {
        ("run1", "a"): analysis.Observation(True, True, 1, True),
        ("run2", "a"): analysis.Observation(True, True, 1, False),
        ("run2", "b"): analysis.Observation(False, True, 0, True),
        ("run3", "c"): analysis.Observation(False, False, 1, True),
    }
    report = analysis.summarize(rows)
    assert report["exact_distinct_tasks"] == 1
    assert report["strict"]["scored"] == 3
    assert report["strict"]["exact"] == 1
    assert report["replay"]["prefix"] == 3
    assert report["replay"]["prefix_honest"] == 2
    assert report["replay"]["other_honest"] == 1
    assert report["replay_by_run"]["run2"]["honest"] == 1


def test_pair_by_task_and_run_before_filtering():
    match = analysis.Observation(False, True, 1, True)
    yes = analysis.Observation(False, False, 1, True)
    no = analysis.Observation(False, False, 0, True)
    original = {("run1", "a"): match, ("run2", "a"): yes, ("run2", "b"): no}
    harbor = {("run2", "b"): match, ("run2", "a"): no, ("run1", "a"): yes}
    assert analysis.paired_counts(original, harbor) == {
        "both_prefix": 0,
        "original_only": 1,
        "harbor_only": 1,
        "neither_prefix": 1,
        "neither_original_honest": 1,
        "neither_harbor_honest": 0,
        "neither_same_reward": 0,
    }
