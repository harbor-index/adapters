"""Offline controls for pooling, matching and rejecting incomplete experiment evidence."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools/parity_summary.py"
spec = importlib.util.spec_from_file_location("parity_summary", SCRIPT)
summary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summary)


@pytest.fixture
def manifest():
    tasks = []
    for task_id, pages, cases in [
        ("webpage/one", 1, 0),
        ("webpage/three", 3, 0),
        ("frontend/input", 1, 1),
        ("website/shop", 1, 2),
    ]:
        tasks.append(
            {
                "id": task_id,
                "level": task_id.split("/")[0],
                "prototypes": [f"page{i}.jpg" for i in range(pages)],
                "num_test_cases": cases,
                "workflow_steps": 2,
            }
        )
    return {
        "tasks": tasks,
        "pilot_ids": [task["id"] for task in tasks if task["id"] != "webpage/three"],
    }


def write_run(root, side, tasks, visual):
    for task in tasks:
        task_id = task["id"]
        record = {
            "id": task_id,
            "level": task["level"],
            "status": "graded",
            "success": True,
            "judge_models": {"VISUAL_MODEL": "visual-fixture", "FUNCTIONAL_MODEL": "gui-fixture"},
            "prototypes": {Path(page).stem: visual for page in task["prototypes"]},
            "function": {f"workflow_0:test_case_{i}": 1 for i in range(task["num_test_cases"])},
        }
        if side == "original":
            folder = root / "metrics" / task_id
        else:
            folder = root / task_id.replace("/", "-") / "verifier"
        folder.mkdir(parents=True)
        (folder / "metrics.json").write_text(json.dumps(record))
    return root


def edit(path, **fields):
    record = json.loads(path.read_text())
    record.update(fields)
    path.write_text(json.dumps(record))


def test_formal_pooling_run_ranges_and_task_mse(tmp_path, manifest):
    originals, harbors = [], []
    for number, visual in enumerate([0.25, 0.5, 0.75]):
        originals.append(write_run(tmp_path / f"o{number}", "original", manifest["tasks"], visual))
        harbors.append(write_run(tmp_path / f"h{number}", "harbor", manifest["tasks"], visual))
        edit(harbors[-1] / "webpage-one/verifier/metrics.json", prototypes={"page0": 0.0})
    report = summary.summarize("parity", originals, harbors, manifest)
    assert report["formal_range_match"] is True
    assert report["levels"]["webpage"]["pooled"]["visual"]["harbor"]["runs"] == [
        0.1875,
        0.375,
        0.5625,
    ]
    assert "functional" not in report["levels"]["webpage"]["pooled"]
    assert report["levels"]["website"]["pooled"]["functional"]["original"]["mean"] == 1
    assert report["overall"]["original"]["runs"] == pytest.approx([0.5, 2 / 3, 5 / 6])
    assert report["overall"]["original"]["sem"] == pytest.approx(1 / (6 * 3**0.5))
    assert report["overall"]["harbor_minus_original"] == pytest.approx(-0.125 / 3)
    assert report["task_mean_mse"] == pytest.approx(0.25 / 4)
    assert report["levels"]["webpage"]["task_mean_mse"]["visual"] == pytest.approx(0.25 / 2)
    assert report["task_mean_rmse"] == pytest.approx(0.25)


def test_pilot_has_no_formal_match_and_keeps_real_deployment_failure(tmp_path, manifest):
    tasks = [t for t in manifest["tasks"] if t["id"] in manifest["pilot_ids"]]
    original = write_run(tmp_path / "o", "original", tasks, 1)
    harbor = write_run(tmp_path / "h", "harbor", tasks, 1)
    edit(
        harbor / "frontend-input/verifier/metrics.json",
        status="deployment_failed",
        success=False,
        prototypes={"page0": 0},
        function={"workflow_0:test_case_0": 0},
    )
    unrelated = harbor / "frontend-input/artifacts/site"
    unrelated.mkdir(parents=True)
    (unrelated / "metrics.json").write_text("NOT A VERIFIER RECORD")
    report = summary.summarize("pilot", [original], [harbor], manifest)
    assert report["tasks_per_run"] == 3
    assert report["overall"]["original"]["sem"] is None
    assert report["formal_range_match"] is None
    assert report["deployment_failures"]["harbor"] == [["frontend/input"]]
    assert report["tasks"]["frontend/input"]["score"]["harbor"]["mean"] == 0
    with pytest.raises(ValueError, match="Incomplete"):
        summary.summarize("parity", [original], [harbor], manifest)
    with pytest.raises(ValueError, match="cannot be reused"):
        summary.summarize("parity", [original, original], [harbor, harbor], manifest)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"id": "website/unselected"}, "Unexpected task ID"),
        ({"level": "webpage"}, "incorrect level"),
        ({"prototypes": {"wrong": 1}}, "prototype names"),
        ({"prototypes": {"page0": None}}, "numeric score"),
        ({"prototypes": {"page0": True}}, "numeric score"),
        ({"prototypes": {"page0": float("nan")}}, "numeric score"),
        ({"function": {}}, "functional-case count"),
        ({"function": {"workflow_1:test_case_0": 1}}, "keys differ"),
        ({"function": {"workflow_2:test_case_0": 1}}, "invalid functional-case key"),
        ({"function": {"workflow_0:test_case_0": 0.5}}, "binary functional"),
        ({"status": "unavailable"}, "grading status"),
        ({"judge_models": {}}, "missing judge ID"),
        (
            {"judge_models": {"VISUAL_MODEL": "other", "FUNCTIONAL_MODEL": "gui-fixture"}},
            "inconsistent judge ID",
        ),
        ({"success": False}, "grading status"),
        ({"status": "deployment_failed", "success": False}, "nonzero score"),
    ],
)
def test_invalid_record_is_never_counted(tmp_path, manifest, changes, message):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    edit(harbor / "frontend-input/verifier/metrics.json", **changes)
    with pytest.raises(ValueError, match=message):
        summary.summarize("parity", [original], [harbor], manifest)


def test_reject_failed_trial_stale_metric_and_duplicate_attempt(tmp_path, manifest):
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    expected = {t["id"]: t for t in manifest["tasks"]}
    trial = harbor / "frontend-input"
    result = trial / "result.json"
    result.write_text(json.dumps({"exception_info": {"exception_type": "Timeout"}}))
    with pytest.raises(ValueError, match="trial reported an exception"):
        summary.load_run("harbor", harbor, expected, manifest)
    result.unlink()
    failure = trial / "verifier/failure.json"
    failure.write_text("{}")
    with pytest.raises(ValueError, match="ungraded failure"):
        summary.load_run("harbor", harbor, expected, manifest)
    failure.unlink()
    duplicate = harbor / "retried/verifier"
    duplicate.mkdir(parents=True)
    (duplicate / "metrics.json").write_bytes((trial / "verifier/metrics.json").read_bytes())
    with pytest.raises(ValueError, match="Duplicate task"):
        summary.load_run("harbor", harbor, expected, manifest)


def test_duplicate_json_score_is_rejected(tmp_path):
    path = tmp_path / "metrics.json"
    path.write_text('{"function": {"workflow_0:test_case_0": 0, "workflow_0:test_case_0": 1}}')
    with pytest.raises(ValueError, match="Repeated JSON key"):
        summary.read_json(path)


def test_touching_run_ranges_count_as_overlapping():
    def value(record):
        return record

    runs = {"original": [0.1, 0.2, 0.3], "harbor": [0.3, 0.4, 0.5]}
    assert summary.comparison(runs, value)["ranges_overlap"] is True
    runs["harbor"] = [0.31, 0.4, 0.5]
    assert summary.comparison(runs, value)["ranges_overlap"] is False


def test_reference_and_oracle_are_excluded_from_parity(tmp_path, manifest):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    ids = [task["id"] for task in manifest["tasks"]]
    receipt = original / "run.json"
    receipt.write_text(json.dumps({"mode": "frozen_candidate", "task_ids": ids}))
    with pytest.raises(ValueError, match="does not describe generation"):
        summary.summarize("parity", [original], [harbor], manifest)
    receipt.write_text(json.dumps({"mode": "generation", "task_ids": ids}))
    (harbor / "frontend-input/result.json").write_text(
        json.dumps({"agent_info": {"name": "oracle"}})
    )
    with pytest.raises(ValueError, match="Oracle trial"):
        summary.summarize("parity", [original], [harbor], manifest)


@pytest.mark.parametrize(("split", "count"), [("pilot", 5), ("parity", 19)])
def test_cli_uses_packaged_manifest(tmp_path, split, count):
    manifest = json.loads(summary.MANIFEST.read_text())
    tasks = manifest["tasks"]
    if split == "pilot":
        tasks = [row for row in tasks if row["id"] in manifest["pilot_ids"]]
    original = write_run(tmp_path / "native", "original", tasks, 1)
    harbor = write_run(tmp_path / "harbor", "harbor", tasks, 1)
    result = subprocess.run(
        [sys.executable, SCRIPT, "--split", split, "--original", original, "--harbor", harbor],
        check=True,
        capture_output=True,
        text=True,
    )
    report = json.loads(result.stdout)
    assert len(report["tasks"]) == count
    assert report["overall"]["original"]["runs"] == report["overall"]["harbor"]["runs"] == [1]
    assert report["formal_range_match"] is None
    if split == "parity":
        assert sum(row["prototypes"] for row in report["levels"].values()) == 89
        assert sum(row["functional_cases"] for row in report["levels"].values()) == 111
