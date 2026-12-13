"""Offline controls for pooling, matching and rejecting incomplete experiment evidence."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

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
                "task_name": task_id.split("/")[1],
                "prototypes": [f"page{i}.jpg" for i in range(pages)],
                "num_test_cases": cases,
                "workflow_steps": 2,
            }
        )
    return {
        "tasks": tasks,
        "pilot_ids": [task["id"] for task in tasks if task["id"] != "webpage/three"],
    }


def write_run(root, side, tasks, visual, *, per_task=False):
    pins = summary.read_json(summary.MANIFEST)
    native_receipt = {
        "mode": "generation",
        "upstream_revision": pins["upstream_revision"],
        "dataset_revision": pins["dataset_revision"],
        "coding_model": "coding-fixture",
        "visual_model": "visual-fixture",
        "functional_model": "gui-fixture",
        "runtime_image": "vision2web-fixture",
        "cpus": 2.0,
        "memory_mb": 3072,
        "timeout_sec": 1000,
        "task_ids": [t["id"] for t in tasks],
    }
    root.mkdir()
    if side == "original" and not per_task:
        (root / "run.json").write_text(json.dumps(native_receipt))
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
        if side == "original" and per_task:
            (folder / "run.json").write_text(json.dumps({**native_receipt, "task_ids": [task_id]}))
        if side == "harbor":
            trial = {
                "id": str(uuid4()),
                "task_name": "zai-org/" + summary.slug(task),
                "trial_name": folder.parent.name,
                "finished_at": "2026-12-13T07:30:00Z",
                "exception_info": None,
                "reward_valid": True,
                "agent_info": {"name": "claude-code", "version": "2.1.221"},
                "config": {"agent": {"name": "claude-code", "model_name": "coding-fixture"}},
                "verifier_result": {"rewards": {"reward": summary.task_reward(record)}},
            }
            (folder.parent / "result.json").write_text(json.dumps(trial))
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
        edit(harbors[-1] / "webpage-one/result.json", verifier_result={"rewards": {"reward": 0}})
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
    diagnostics = report["diagnostics"]
    assert diagnostics["largest_task_mean_gaps"] == [
        {
            "id": "webpage/one",
            "original_mean": 0.5,
            "harbor_mean": 0.0,
            "harbor_minus_original": -0.5,
        }
    ]
    assert diagnostics["pooled_harbor_minus_original_by_level"]["webpage"] == {
        "score": -0.125,
        "visual": -0.125,
    }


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
    edit(harbor / "frontend-input/result.json", verifier_result={"rewards": {"reward": 0}})
    unrelated = harbor / "frontend-input/artifacts/site"
    unrelated.mkdir(parents=True)
    (unrelated / "metrics.json").write_text("NOT A VERIFIER RECORD")
    report = summary.summarize("pilot", [original], [harbor], manifest)
    assert report["tasks_per_run"] == 3
    assert report["overall"]["original"]["sem"] is None
    assert report["formal_range_match"] is None
    assert report["deployment_failures"]["harbor"] == [["frontend/input"]]
    assert report["diagnostics"]["one_sided_deployment_failures"] == [
        {"round": 1, "original_only": [], "harbor_only": ["frontend/input"]}
    ]
    assert report["diagnostics"]["pooled_harbor_minus_original_by_level"]["frontend"] == {
        "score": -1,
        "visual": -1,
        "functional": -1,
    }
    assert report["tasks"]["frontend/input"]["score"]["harbor"]["mean"] == 0
    with pytest.raises(ValueError, match="selected tasks"):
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
    original = result.read_bytes()
    edit(result, exception_info={"exception_type": "Timeout"})
    with pytest.raises(ValueError, match="trial reported an exception"):
        summary.load_run("harbor", harbor, expected, manifest)
    result.write_bytes(original)
    failure = trial / "verifier/failure.json"
    failure.write_text("{}")
    with pytest.raises(ValueError, match="ungraded failure"):
        summary.load_run("harbor", harbor, expected, manifest)
    failure.unlink()
    duplicate = harbor / "z-retried/verifier"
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


def test_diagnostics_rank_tied_gaps_by_id_and_compare_failures_within_each_round():
    tasks = {}
    # Insert in reverse ID order. Ties also straddle the five-row display limit.
    for key, gap in (
        ("g", 0),
        ("f", -0.125),
        ("e", 0.125),
        ("d", 0.25),
        ("c", -0.25),
        ("b", 0.5),
        ("a", -0.5),
    ):
        tasks[key] = {
            "score": {
                "original": {"mean": 0.5},
                "harbor": {"mean": 0.5 + gap},
                "harbor_minus_original": gap,
            }
        }
    failures = {"original": [["a", "c"], ["b"]], "harbor": [["b", "c"], ["a"]]}
    result = summary.diagnostics(tasks, {}, failures)
    assert [row["id"] for row in result["largest_task_mean_gaps"]] == ["a", "b", "c", "d", "e"]
    assert [row["harbor_minus_original"] for row in result["largest_task_mean_gaps"]] == [
        -0.5,
        0.5,
        -0.25,
        0.25,
        0.125,
    ]
    assert result["one_sided_deployment_failures"] == [
        {"round": 1, "original_only": ["a"], "harbor_only": ["b"]},
        {"round": 2, "original_only": ["b"], "harbor_only": ["a"]},
    ]


def test_reference_and_oracle_are_excluded_from_parity(tmp_path, manifest):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    ids = [task["id"] for task in manifest["tasks"]]
    receipt = original / "run.json"
    edit(receipt, mode="frozen_candidate", task_ids=ids)
    with pytest.raises(ValueError, match="does not describe generation"):
        summary.summarize("parity", [original], [harbor], manifest)
    edit(receipt, mode="generation", task_ids=ids)
    edit(harbor / "frontend-input/result.json", agent_info={"name": "oracle"})
    with pytest.raises(ValueError, match="Claude Code generation trial"):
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


@pytest.mark.parametrize("missing", ["native_batch", "native_task", "harbor_task"])
def test_missing_provenance_fails_closed(tmp_path, manifest, missing):
    original = write_run(
        tmp_path / "o", "original", manifest["tasks"], 0.4, per_task=missing == "native_task"
    )
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.4)
    paths = {
        "native_batch": original / "run.json",
        "native_task": original / "metrics/website/shop/run.json",
        "harbor_task": harbor / "website-shop/result.json",
    }
    paths[missing].unlink()
    with pytest.raises(ValueError, match="Missing evidence"):
        summary.summarize("parity", [original], [harbor], manifest)


def test_native_single_task_receipts_match_batch_output(tmp_path, manifest):
    batch = write_run(tmp_path / "batch", "original", manifest["tasks"], 0.5)
    grouped = write_run(tmp_path / "grouped", "original", manifest["tasks"], 0.5, per_task=True)
    harbor = write_run(tmp_path / "harbor", "harbor", manifest["tasks"], 0.25)
    actual = summary.summarize("parity", [grouped], [harbor], manifest)
    assert actual == summary.summarize("parity", [batch], [harbor], manifest)
    assert actual["generation"]["coding_model"] == "coding-fixture"
    receipt = grouped / "metrics/website/shop/run.json"
    edit(receipt, task_ids=["frontend/input"])
    with pytest.raises(ValueError, match="selected tasks"):
        summary.summarize("parity", [grouped], [harbor], manifest)


def test_mixed_layout_and_unpinned_source_are_rejected(tmp_path, manifest):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5, per_task=True)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    receipt = original / "metrics/website/shop/run.json"
    (original / "run.json").write_bytes(receipt.read_bytes())
    with pytest.raises(ValueError, match="Ambiguous"):
        summary.summarize("parity", [original], [harbor], manifest)
    (original / "run.json").unlink()
    manifest["upstream_revision"] = summary.read_json(receipt)["upstream_revision"]
    edit(receipt, upstream_revision="wrong-revision")
    with pytest.raises(ValueError, match="upstream_revision"):
        summary.summarize("parity", [original], [harbor], manifest)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"reward_valid": False}, "invalid reward"),
        ({"finished_at": None}, "did not record completion"),
        ({"task_name": "zai-org/vision2web-webpage-one"}, "task name"),
        ({"trial_name": "stale"}, "trial name"),
        ({"agent_info": {"name": "noop"}}, "generation trial"),
        ({"config": {"agent": {"name": "claude-code", "model_name": "different"}}}, "coding_model"),
        (
            {
                "config": {
                    "agent": {
                        "name": "claude-code",
                        "load_trajectory": "old",
                        "model_name": "coding-fixture",
                    }
                }
            },
            "reused a trajectory",
        ),
        (
            {
                "config": {
                    "agent": {"name": "claude-code", "model_name": "coding-fixture"},
                    "environment": {"override_memory_mb": 8192},
                }
            },
            "memory_mb",
        ),
        ({"verifier_result": {"rewards": {"reward": 0}}}, "differs from verifier metrics"),
        ({"verifier_result": {"rewards": {"reward": True}}}, "differs from verifier metrics"),
    ],
)
def test_harbor_receipt_must_match_the_task_and_generation(tmp_path, manifest, changes, message):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    edit(harbor / "frontend-input/result.json", **changes)
    with pytest.raises(ValueError, match=message):
        summary.summarize("parity", [original], [harbor], manifest)


def test_rejects_same_harbor_trial_under_a_second_round_name(tmp_path, manifest):
    originals = [
        write_run(tmp_path / f"o{i}", "original", manifest["tasks"], 0.5) for i in range(2)
    ]
    harbors = [write_run(tmp_path / f"h{i}", "harbor", manifest["tasks"], 0.5) for i in range(2)]
    path = Path("frontend-input/result.json")
    edit(harbors[1] / path, id=summary.read_json(harbors[0] / path)["id"])
    with pytest.raises(ValueError, match="repeated Harbor trial ID"):
        summary.summarize("parity", originals, harbors, manifest)


OVERRIDES = {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "25", "API_TIMEOUT_MS": "720000"}


def apply_harbor_env(root, env):
    for path in root.glob("*/result.json"):
        receipt = summary.read_json(path)
        receipt["config"]["agent"]["env"] = env
        path.write_text(json.dumps(receipt))


@pytest.mark.parametrize(
    ("native", "harbor_env"),
    [
        ({}, OVERRIDES),
        (OVERRIDES, {}),
        (OVERRIDES, {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "25"}),
        (OVERRIDES, {**OVERRIDES, "API_TIMEOUT_MS": "719999"}),
    ],
)
def test_coding_environment_must_match_both_sides(tmp_path, manifest, native, harbor_env):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    edit(original / "run.json", coding_env_overrides=native)
    apply_harbor_env(harbor, harbor_env)
    with pytest.raises(ValueError, match="coding_env_overrides"):
        summary.summarize("parity", [original], [harbor], manifest)


def test_coding_environment_is_allowlisted_and_frozen_across_rounds(tmp_path, manifest):
    originals, harbors = [], []
    for i, overrides in enumerate(
        [OVERRIDES, {**OVERRIDES, "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "30"}]
    ):
        original = write_run(tmp_path / f"o{i}", "original", manifest["tasks"], 0.5)
        harbor = write_run(tmp_path / f"h{i}", "harbor", manifest["tasks"], 0.5)
        edit(original / "run.json", coding_env_overrides=overrides)
        apply_harbor_env(harbor, {**overrides, "UNRELATED_FIXTURE_VARIABLE": "private-test-value"})
        originals.append(original)
        harbors.append(harbor)
    report = summary.summarize("parity", originals[:1], harbors[:1], manifest)
    assert report["generation"]["coding_env_overrides"] == OVERRIDES
    assert "private-test-value" not in json.dumps(report)
    with pytest.raises(ValueError, match="coding_env_overrides"):
        summary.summarize("parity", originals, harbors, manifest)
