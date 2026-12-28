"""Offline controls for pooling, matching and rejecting incomplete experiment evidence."""

import hashlib
import importlib.util
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools/parity_summary.py"
spec = importlib.util.spec_from_file_location("parity_summary", SCRIPT)
summary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summary)

CLEARED_HARBOR_ALIASES = {"ANTHROPIC_DEFAULT_FABLE_MODEL": "", "CLAUDE_CODE_SUBAGENT_MODEL": ""}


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
        "run_id": str(uuid4()),
        "mode": "generation",
        "upstream_revision": pins["upstream_revision"],
        "dataset_revision": pins["dataset_revision"],
        "coding_model": "coding-fixture",
        "visual_model": "visual-fixture",
        "functional_model": "gui-fixture",
        "runtime_image": "vision2web-fixture",
        "runtime_image_id": "sha256:" + "0" * 64,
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
            record["run_id"] = str(uuid4()) if per_task else native_receipt["run_id"]
        else:
            folder = root / task_id.replace("/", "-") / "verifier"
        folder.mkdir(parents=True)
        (folder / "metrics.json").write_text(json.dumps(record))
        if side == "original" and per_task:
            (folder / "run.json").write_text(
                json.dumps({**native_receipt, "task_ids": [task_id], "run_id": record["run_id"]})
            )
        if side == "harbor":
            write_transcript(
                folder.parent,
                [{"type": "result", "subtype": "success", "is_error": False}],
            )
            template = summary.PACKAGE_DIR / "task-template/task.toml"
            toml = template.read_text().replace("{{TASK_NAME}}", "zai-org/" + summary.slug(task))
            toml = toml.replace("{{LEVEL}}", task["level"]).replace("8192", "3072")
            (folder.parent / "task.toml").write_text(toml.replace("36000", "1000"))
            trial = {
                "id": str(uuid4()),
                "task_name": "zai-org/" + summary.slug(task),
                "trial_name": folder.parent.name,
                "finished_at": "2026-12-13T07:30:00Z",
                "exception_info": None,
                "reward_valid": True,
                "agent_info": {"name": "claude-code", "version": "2.1.221"},
                "config": {
                    "environment": {"type": "docker"},
                    "agent": {
                        "name": "claude-code",
                        "model_name": "coding-fixture",
                        "env": CLEARED_HARBOR_ALIASES,
                    },
                },
                "verifier_result": {"rewards": {"reward": summary.task_reward(record)}},
            }
            (folder.parent / "result.json").write_text(json.dumps(trial))
    return root


def edit(path, **fields):
    record = json.loads(path.read_text())
    record.update(fields)
    path.write_text(json.dumps(record))


def harbor_recovery_fixture(tmp_path, manifest, change=""):
    """One completed generation, an interrupted verifier and a fresh verifier lock."""
    native = write_run(tmp_path / "native", "original", manifest["tasks"], 1)
    harbor = write_run(tmp_path / "harbor", "harbor", manifest["tasks"], 1)
    trial = harbor / "website-shop"
    folder = trial / "grading-recovery"
    folder.mkdir()
    result = summary.read_json(trial / "result.json")
    model_env = {
        "VISION2WEB_VISUAL_MODEL": "visual-fixture",
        "VISION2WEB_FUNCTIONAL_MODEL": "gui-fixture",
    }
    config = result["config"]
    config["verifier"] = {"env": model_env, "disable": False}
    task = {"digest": "sha256:" + "d" * 64, "name": "vision2web-website-shop"}
    lock = {"task": task, "verifier": config["verifier"]}
    original_id = str(uuid4())
    ref = {
        "action": "regrade",
        "type": "local",
        "path": "/evidence/source",
        "trial_id": original_id,
    }

    def at(second):
        return f"2026-12-13T07:00:{second:02d}Z"

    def write(path, value):
        text = json.dumps(value, sort_keys=True, separators=(",", ":"))
        path.write_text(text)
        return hashlib.sha256(text.encode()).hexdigest()

    original = {
        **result,
        "trial_name": "source",
        "id": original_id,
        "agent_execution": {"started_at": at(0), "finished_at": at(10)},
        "verifier_environment_mode": "separate",
        "verifier": {"started_at": at(12), "finished_at": at(14)},
        "reward_valid": False,
        "verifier_result": None,
        "finished_at": at(16),
        "exception_info": {"exception_type": "RewardFileNotFoundError", "occurred_at": at(15)},
    }
    result["config"] = {**config, "source_trial": ref}
    result["started_at"] = at(20)
    result["agent_execution"] = None
    result["verifier"] = {"started_at": at(21), "finished_at": at(23)}
    tree = {
        "start.sh": [0o100755, 24, "a" * 64],
        "node_modules": [0o40755, "dir"],
        "node_modules/.bin": [0o40755, "dir"],
        "node_modules/.bin/tool": [0o120777, "link", "../tool"],
        "node_modules/tool": [0o100755, 32, "b" * 64],
    }
    replay = {**tree, "node_modules/.bin/tool": tree["node_modules/tool"]}
    if change == "old score":
        original["verifier_result"] = {"rewards": {"reward": 0}}
    if change == "agent error":
        original["exception_info"]["occurred_at"] = at(8)
    if change == "more coding":
        result["agent_execution"] = original["agent_execution"]
    if change == "chain":
        original["config"]["source_trial"] = ref
    if change == "different model":
        result["agent_info"] = {**result["agent_info"], "version": "other"}
    if change == "different input":
        replay["start.sh"] = [0o100755, 24, "c" * 64]
    if change == "timing":
        result["started_at"] = at(17)
    if change == "different trial":
        ref["trial_id"] = str(uuid4())
    if change == "escape":
        tree["node_modules/.bin/tool"] = [0o120777, "link", "../../../tool"]
    if change == "cycle":
        tree["node_modules/.bin/tool"] = [0o120777, "link", "tool"]
    if change == "missing path":
        del replay["node_modules/tool"]
    if change == "duplicate id":
        result["id"] = original_id
    if change == "unrelated task":
        result["config"]["task"] = {"path": "/wrong"}
    if change == "different lock":
        lock["agent"] = {"mode": "before"}
    site = {"entries": len(tree), "sha256": write(folder / "source-files.json", tree)}
    write(folder / "restored-files.json", replay)
    transcript = hashlib.sha256((trial / "agent/claude-code.txt").read_bytes()).hexdigest()
    failure = write(
        folder / "source-failure.json",
        {"status": "infrastructure_error", "category": "visual_evidence", "id": "website/shop"},
    )
    previous = {
        "source_result_sha256": write(folder / "source-result.json", original),
        "source_lock_sha256": write(folder / "source-lock.json", lock),
        "task": "website/shop",
        "phase": "grading",
        "side": "harbor",
        "source_name": "source",
        "source_trial": original_id,
        "observed_agent_stop": "success",
        "metric_present_at_hold": False,
        "new_label": "recheck",
        "source_failure_sha256": failure,
        "task_digest": task["digest"],
        "transcript_sha256": transcript,
        "source_artifacts": site,
    }
    if change == "reported metric":
        previous["metric_present_at_hold"] = True
    incident = write(
        folder / "incident.json",
        {"time": datetime.fromisoformat(at(17)).timestamp(), "trials": {"first": previous}},
    )
    pin = write(
        folder / "authorization.json",
        {
            "project": "website/shop",
            "method": "harbor trials regrade",
            "round": 2 if change == "round" else 1,
            "source_label": "first",
            "source_trial": original_id,
            "source_lock": previous["source_lock_sha256"],
            "source_result": previous["source_result_sha256"],
            "source_artifacts": site,
            "source_web_agent": transcript,
            "source_task": task["digest"],
            "judges": model_env,
            "time": datetime.fromisoformat(at(18)).timestamp(),
            "incident_sha256": incident,
            "evaluation_trial_name": result["trial_name"],
            "evaluation_label": "recheck",
        },
    )
    now = {**lock, "source_trial": {**ref, "task": task}}
    if change == "different lock":
        now["agent"] = {"mode": "after"}
    lock_hash = write(trial / "lock.json", now)
    write(trial / "result.json", result)
    if change == "transcript":
        (trial / "agent/claude-code.txt").open("a").write("\n")
    return native, harbor, {pin: lock_hash}


def test_recovered_harbor_verification_preserves_one_generation(tmp_path, manifest):
    n, h, pins = harbor_recovery_fixture(tmp_path, manifest)
    report = summary.summarize("parity", [n], [h], manifest, harbor_recovery_pins=pins)
    assert report["tasks_per_run"] == 4 and report["runs_per_side"] == 1
    [proof] = report["generation"]["harbor_evaluation_recoveries"]
    assert proof["task"] == "website/shop" and proof["source_trial"] != proof["evaluation_trial"]
    assert proof["authorization_sha256"] in pins
    assert report["task_mean_mse"] == 0
    for incorrect in (
        {},
        {next(iter(pins)): "0" * 64},
        {"1" * 64: next(iter(pins.values()))},
        {**pins, "2" * 64: "3" * 64},
    ):
        with pytest.raises(ValueError):
            summary.summarize("parity", [n], [h], manifest, harbor_recovery_pins=incorrect)


@pytest.mark.parametrize(
    "change",
    [
        "old score",
        "agent error",
        "more coding",
        "chain",
        "different model",
        "different input",
        "timing",
        "different trial",
        "escape",
        "cycle",
        "missing path",
        "duplicate id",
        "unrelated task",
        "different lock",
        "reported metric",
        "round",
        "transcript",
    ],
)
def test_inconsistent_harbor_recovery_rejected_even_with_pins(tmp_path, manifest, change):
    n, h, pins = harbor_recovery_fixture(tmp_path, manifest, change)
    with pytest.raises(ValueError):
        summary.summarize("parity", [n], [h], manifest, harbor_recovery_pins=pins)


def test_resource_evidence_is_required_for_formal_and_disclosed_for_pilot(tmp_path, manifest):
    for split in ("pilot", "parity"):
        tasks = [
            t for t in manifest["tasks"] if split == "parity" or t["id"] in manifest["pilot_ids"]
        ]
        original = write_run(tmp_path / f"original-{split}", "original", tasks, 1)
        harbor = write_run(tmp_path / f"harbor-{split}", "harbor", tasks, 1)
        (harbor / "website-shop/task.toml").unlink()
        if split == "pilot":
            report = summary.summarize(split, [original], [harbor], manifest)
            assert report["generation"]["harbor_tasks_without_resource_evidence"] == [
                "website/shop"
            ]
            assert any("resource limits are unverified" in note for note in report["warnings"])
        else:
            with pytest.raises(ValueError, match=r"Missing evidence: .*task\.toml"):
                summary.summarize(split, [original], [harbor], manifest)


@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        ("zai-org/vision2web-website-shop", "zai-org/vision2web-website-other", "identity"),
        ("memory_mb = 3072", "memory_mb = 8192", "memory_mb"),
        ("cpus = 2", "cpus = 1", "cpus"),
        ("[verifier]\ntimeout_sec = 1000", "[verifier]\ntimeout_sec = 600", "timeout_sec"),
    ],
)
def test_archived_task_identity_and_inherited_limits(tmp_path, manifest, old, new, reason):
    original = write_run(tmp_path / "native", "original", manifest["tasks"], 1)
    harbor = write_run(tmp_path / "harbor", "harbor", manifest["tasks"], 1)
    task_file = harbor / "website-shop/task.toml"
    task_file.write_text(task_file.read_text().replace(old, new, 1))
    with pytest.raises(ValueError, match=reason):
        summary.summarize("parity", [original], [harbor], manifest)


def test_harbor_resolves_resource_overrides_phase_caps_and_multipliers(tmp_path, manifest):
    original = write_run(tmp_path / "native", "original", manifest["tasks"], 1)
    harbor = write_run(tmp_path / "harbor", "harbor", manifest["tasks"], 1)
    trial = harbor / "website-shop/result.json"
    spec = trial.with_name("task.toml")
    spec.write_text(spec.read_text().replace("3072", "8192").replace("cpus = 2", "cpus = 4"))
    config = summary.read_json(trial)["config"]
    config.update(
        environment={"type": "docker", "override_memory_mb": 3072, "override_cpus": 2},
        timeout_multiplier=2,
        verifier_timeout_multiplier=4,
        verifier={"override_timeout_sec": 300, "max_timeout_sec": 250},
    )
    config["agent"].update(override_timeout_sec=700, max_timeout_sec=500)
    edit(trial, config=config)
    report = summary.summarize("parity", [original], [harbor], manifest)
    assert report["generation"]["timeout_sec"] == 1000
    config["verifier"]["max_timeout_sec"] = 100
    edit(trial, config=config)
    with pytest.raises(ValueError, match="timeout_sec"):
        summary.summarize("parity", [original], [harbor], manifest)
    config["environment"]["cpu_enforcement_policy"] = "request"
    edit(trial, config=config)
    with pytest.raises(ValueError, match="enforce a limit"):
        summary.summarize("parity", [original], [harbor], manifest)


def test_regrading_a_trial_never_counts_as_fresh_generation(tmp_path, manifest):
    original = write_run(tmp_path / "native", "original", manifest["tasks"], 1)
    harbor = write_run(tmp_path / "harbor", "harbor", manifest["tasks"], 1)
    trial = harbor / "website-shop/result.json"
    config = summary.read_json(trial)["config"]
    edit(
        trial,
        config={
            **config,
            "source_trial": {"type": "hub", "action": "regrade", "trial_id": str(uuid4())},
        },
    )
    with pytest.raises(ValueError, match="not a new generation"):
        summary.summarize("parity", [original], [harbor], manifest)


def test_legacy_native_judge_directory_cannot_mix_with_new_layout(tmp_path, manifest):
    originals, harbors = [], []
    for index in range(2):
        originals.append(write_run(tmp_path / f"native-{index}", "original", manifest["tasks"], 1))
        harbors.append(write_run(tmp_path / f"harbor-{index}", "harbor", manifest["tasks"], 1))
    edit(originals[1] / "run.json", judge_working_directory="/logs/verifier/qa")
    with pytest.raises(ValueError, match="judge_working_directory"):
        summary.summarize("parity", originals, harbors, manifest)
    edit(originals[0] / "run.json", judge_working_directory="/logs/verifier/qa")
    report = summary.summarize("parity", originals, harbors, manifest)
    assert report["generation"]["judge_working_directory"] == "/logs/verifier/qa"


def test_formal_pooling_run_ranges_and_task_mse(tmp_path, manifest):
    originals, harbors = [], []
    for number, visual in enumerate([0.25, 0.5, 0.75]):
        originals.append(write_run(tmp_path / f"o{number}", "original", manifest["tasks"], visual))
        harbors.append(write_run(tmp_path / f"h{number}", "harbor", manifest["tasks"], visual))
        edit(harbors[-1] / "webpage-one/verifier/metrics.json", prototypes={"page0": 0.0})
        edit(harbors[-1] / "webpage-one/result.json", verifier_result={"rewards": {"reward": 0}})
    report = summary.summarize("parity", originals, harbors, manifest)
    assert report["formal_range_match"] is True
    assert report["generation"]["harbor_model_aliases_explicitly_cleared"] is True
    assert report["warnings"] == []
    # A valid judged zero still counts as graded.
    assert report["grading_coverage"]["webpage"]["both_graded_without_agent_stop"] == 6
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


def test_three_pilot_rounds_pool_only_the_selected_ids_and_remain_diagnostic(tmp_path, manifest):
    tasks = [t for t in manifest["tasks"] if t["id"] in manifest["pilot_ids"]]
    originals = [
        write_run(tmp_path / f"o{i}", "original", tasks, score, per_task=True)
        for i, score in enumerate((0.25, 0.5, 0.75))
    ]
    harbors = [write_run(tmp_path / f"h{i}", "harbor", tasks, 0.25) for i in range(3)]
    report = summary.summarize("pilot", originals, harbors, manifest)
    assert report["runs_per_side"] == 3
    assert report["tasks_per_run"] == len(tasks)
    assert set(report["tasks"]) == set(manifest["pilot_ids"])
    assert report["overall"]["original"]["runs"] == pytest.approx([0.5, 2 / 3, 5 / 6])
    assert report["overall"]["original"]["sem"] == pytest.approx(1 / (6 * 3**0.5))
    assert report["overall"]["harbor"]["sem"] == 0
    assert report["overall"]["ranges_overlap"] is True
    assert report["formal_range_match"] is None
    assert any("diagnostic" in msg for msg in report["warnings"])
    for n, m in [(0, 0), (2, 1), (3, 2), (4, 4)]:
        with pytest.raises(ValueError, match="Expected paired runs"):
            summary.summarize("pilot", (originals * 2)[:n], (harbors * 2)[:m], manifest)


@pytest.mark.parametrize("defect", ["native_id", "harbor_id", "missing_task", "legacy", "limits"])
def test_repeated_pilot_requires_independent_complete_rounds(tmp_path, manifest, defect):
    tasks = [t for t in manifest["tasks"] if t["id"] in manifest["pilot_ids"]]
    originals = [
        write_run(tmp_path / f"o{i}", "original", tasks, 0.5, per_task=True) for i in range(2)
    ]
    harbors = [write_run(tmp_path / f"h{i}", "harbor", tasks, 0.5) for i in range(2)]
    valid = summary.summarize("pilot", originals, harbors, manifest)
    assert valid["formal_range_match"] is None
    with pytest.raises(ValueError, match="cannot be reused"):
        summary.summarize("pilot", originals, harbors[:1] * 2, manifest)
    task_id = "webpage/one"
    metrics = Path("metrics") / task_id
    trial = Path("webpage-one")
    if defect == "native_id":
        prior = summary.read_json(originals[0] / metrics / "run.json")["run_id"]
        for name in ("run.json", "metrics.json"):
            edit(originals[1] / metrics / name, run_id=prior)
    elif defect == "harbor_id":
        prior = summary.read_json(harbors[0] / trial / "result.json")["id"]
        edit(harbors[1] / trial / "result.json", id=prior.upper())
    elif defect == "missing_task":
        (originals[1] / metrics / "metrics.json").unlink()
    elif defect == "legacy":
        write_session(legacy_task(originals[1], task_id), task_id)
    else:
        (harbors[0] / trial / "task.toml").unlink()
    with pytest.raises(ValueError):
        summary.summarize("pilot", originals, harbors, manifest)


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


REFILL = {
    "type": "result",
    "subtype": "success",
    "is_error": True,
    "terminal_reason": "rapid_refill_breaker",
    "api_error_status": None,
}
SCORED_EXIT = {
    "exception_type": "NonZeroAgentExitCodeError",
    "policy": {"should_grade": True, "has_valid_reward": True, "should_retry": False},
    "exception_traceback": "synthetic traceback from the fixture\n",
}


def write_transcript(trial, events):
    transcript = trial / "agent/claude-code.txt"
    transcript.parent.mkdir(exist_ok=True)
    transcript.write_text("".join(json.dumps(event) + "\n" for event in events))
    return transcript


def test_matching_deployment_zeros_do_not_establish_grading_parity(tmp_path, manifest):
    originals = []
    harbors = []
    for i in range(3):
        originals.append(write_run(tmp_path / f"o{i}", "original", manifest["tasks"], 0))
        harbors.append(write_run(tmp_path / f"h{i}", "harbor", manifest["tasks"], 0))
        for task in manifest["tasks"]:
            result = harbors[-1] / task["id"].replace("/", "-")
            for directory in (originals[-1] / "metrics" / task["id"], result / "verifier"):
                edit(
                    directory / "metrics.json",
                    status="deployment_failed",
                    success=False,
                    function={
                        f"workflow_0:test_case_{j}": 0 for j in range(task["num_test_cases"])
                    },
                )
            edit(result / "result.json", verifier_result={"rewards": {"reward": 0}})
    report = summary.summarize("parity", originals, harbors, manifest)
    assert report["overall"]["ranges_overlap"] is True
    assert report["task_mean_mse"] == 0
    assert report["formal_range_match"] is None
    assert len(report["warnings"]) == 3
    assert sum(level["neither_graded"] for level in report["grading_coverage"].values()) == 12


@pytest.mark.parametrize("affected", ["frontend", "all"])
def test_matching_grades_only_after_stops_are_inconclusive(tmp_path, manifest, affected):
    originals = []
    harbors = []
    for i in range(3):
        originals.append(write_run(tmp_path / f"o{i}", "original", manifest["tasks"], 0.5))
        harbors.append(write_run(tmp_path / f"h{i}", "harbor", manifest["tasks"], 0.5))
        for task in manifest["tasks"]:
            if affected == "all" or task["level"] == affected:
                trial = harbors[-1] / task["id"].replace("/", "-")
                write_transcript(trial, [{"type": "assistant"}, REFILL])
    report = summary.summarize("parity", originals, harbors, manifest)
    assert report["overall"]["ranges_overlap"] is True
    assert report["task_mean_mse"] == 0
    assert report["formal_range_match"] is None
    assert len(report["warnings"]) == (3 if affected == "all" else 1)
    assert report["grading_coverage"]["frontend"]["both_graded"] == 3
    assert report["grading_coverage"]["frontend"]["both_graded_without_agent_stop"] == 0


def test_paired_breaker_reports_deployed_scores_and_valid_deployment_failures(tmp_path, manifest):
    originals = [
        write_run(tmp_path / f"o{i}", "original", manifest["tasks"], 0.5) for i in range(2)
    ]
    harbors = [write_run(tmp_path / f"h{i}", "harbor", manifest["tasks"], 0.5) for i in range(2)]
    task_id = "frontend/input"
    edit(
        originals[0] / "metrics" / task_id / "metrics.json",
        agent_termination="rapid_refill_breaker",
    )
    for i, harbor in enumerate(harbors):
        trial = harbor / "frontend-input"
        write_transcript(trial, [{"type": "assistant"}, REFILL])
        if i == 0:
            edit(
                trial / "result.json",
                exception_info=SCORED_EXIT,
                verifier_result={"rewards": {"reward": 0}},
            )
            (trial / "exception.txt").write_text(SCORED_EXIT["exception_traceback"])
            edit(
                trial / "verifier/metrics.json",
                status="deployment_failed",
                success=False,
                prototypes={"page0": 0},
                function={"workflow_0:test_case_0": 0},
            )
        # A process returning 0 can carry the same terminal error without a Harbor exception.
    report = summary.summarize("parity", originals, harbors, manifest)
    expected = {task_id: "rapid_refill_breaker"}
    assert report["agent_terminations"] == {
        "original": [expected, {}],
        "harbor": [expected, expected],
    }
    assert report["deployment_failures"] == {"original": [[], []], "harbor": [[task_id], []]}
    assert report["grading_coverage"]["frontend"] == {
        "pairs": 2,
        "both_graded": 1,
        "only_original_graded": 1,
        "only_harbor_graded": 0,
        "neither_graded": 0,
        "pairs_with_agent_stop": 2,
        "both_graded_without_agent_stop": 0,
    }
    assert report["warnings"] == ["frontend: every fully graded pair involved an early agent stop."]
    assert report["tasks"][task_id]["score"]["harbor"]["runs"] == [0, 0.75]
    breakdown = report["diagnostics"]["task_mean_mse_by_agent_stop"]
    assert breakdown["with_agent_stop"] == {"tasks": 1, "mse_contribution": 0.375**2 / 4}
    assert breakdown["without_agent_stop"] == {"tasks": 3, "mse_contribution": 0}
    assert sum(row["mse_contribution"] for row in breakdown.values()) == report["task_mean_mse"]


@pytest.mark.parametrize(
    "exception",
    [
        {**SCORED_EXIT, "exception_type": "ContextWindowExceededError"},
        {**SCORED_EXIT, "exception_type": "ApiConnectionClosedError"},
        {**SCORED_EXIT, "policy_override": {}},
        {**SCORED_EXIT, "policy": {**SCORED_EXIT["policy"], "should_retry": 0}},
        {**SCORED_EXIT, "policy": {**SCORED_EXIT["policy"], "has_valid_reward": False}},
        {**SCORED_EXIT, "policy": {**SCORED_EXIT["policy"], "extra_field": True}},
        {"exception_type": "NonZeroAgentExitCodeError"},
    ],
)
def test_harbor_breaker_needs_precise_unmodified_policy(tmp_path, manifest, exception):
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    trial = harbor / "frontend-input"
    edit(trial / "result.json", exception_info=exception)
    write_transcript(trial, [REFILL])
    with pytest.raises(ValueError, match="trial reported an exception"):
        summary.load_run("harbor", harbor, {t["id"]: t for t in manifest["tasks"]}, manifest)


@pytest.mark.parametrize(
    "events",
    [
        None,
        [],
        [REFILL, REFILL],
        [{**REFILL, "subtype": "error_during_execution"}],
        [{**REFILL, "is_error": False}],
        [{**REFILL, "is_error": 1}],
        [{**REFILL, "terminal_reason": "unknown"}],
        [{**REFILL, "api_error_status": 429}],
        [{k: v for k, v in REFILL.items() if k != "api_error_status"}],
        [{"type": "error"}, REFILL],
        [{"type": "result", "subtype": "success", "is_error": False}],
    ],
)
def test_harbor_scored_exception_requires_unambiguous_breaker_stream(tmp_path, manifest, events):
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    trial = harbor / "frontend-input"
    edit(trial / "result.json", exception_info=SCORED_EXIT)
    if events is not None:
        write_transcript(trial, events)
    else:
        (trial / "agent/claude-code.txt").unlink()
    with pytest.raises(ValueError, match="Harbor"):
        summary.load_run("harbor", harbor, {t["id"]: t for t in manifest["tasks"]}, manifest)


def test_clean_harbor_receipt_cannot_replace_missing_terminal_evidence(tmp_path, manifest):
    original = write_run(tmp_path / "original", "original", manifest["tasks"], 1)
    harbor = write_run(tmp_path / "harbor", "harbor", manifest["tasks"], 1)
    (harbor / "website-shop/agent/claude-code.txt").unlink()
    with pytest.raises(ValueError, match="Missing Harbor agent transcript"):
        summary.summarize("parity", [original], [harbor], manifest)


def test_clean_harbor_receipt_does_not_mask_recorded_stream_errors(tmp_path, manifest):
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    trial = harbor / "frontend-input"
    expected = {t["id"]: t for t in manifest["tasks"]}
    healthy = {"type": "result", "subtype": "success", "is_error": False}
    write_transcript(trial, [healthy])
    assert (
        "agent_termination"
        not in summary.load_run("harbor", harbor, expected, manifest)["frontend/input"]
    )
    write_transcript(trial, [{**healthy, "api_error_status": 500}])
    with pytest.raises(ValueError, match="failed Harbor agent result"):
        summary.load_run("harbor", harbor, expected, manifest)
    write_transcript(trial, [REFILL])
    remove_field(trial / "result.json", "reward_valid")
    with pytest.raises(ValueError, match="valid verifier reward"):
        summary.load_run("harbor", harbor, expected, manifest)


def test_network_error_with_missing_start_script_cannot_count_as_zero(tmp_path, manifest):
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0)
    expected = {t["id"]: t for t in manifest["tasks"]}
    trial = harbor / "frontend-input"
    edit(
        trial / "verifier/metrics.json",
        success=False,
        status="deployment_failed",
        deployment="missing_start_script",
        function={"workflow_0:test_case_0": 0},
    )
    result = trial / "result.json"
    edit(result, verifier_result={"rewards": {"reward": 0.0}})
    records = summary.load_run("harbor", harbor, expected, manifest)
    assert records["frontend/input"]["status"] == "deployment_failed"

    # A completed verifier can write the same zero after a connection failure.
    write_transcript(trial, [{**REFILL, "terminal_reason": "api_error"}])
    error = {
        "exception_type": "NetworkConnectionError",
        "policy": {"should_retry": True, "should_grade": True, "has_valid_reward": False},
    }
    edit(result, reward_valid=False, exception_info=error)
    with pytest.raises(ValueError, match="invalid reward"):
        summary.load_run("harbor", harbor, expected, manifest)
    edit(result, reward_valid=True)
    with pytest.raises(ValueError, match="trial reported an exception"):
        summary.load_run("harbor", harbor, expected, manifest)
    edit(result, exception_info=None)
    with pytest.raises(ValueError, match="Unrecognized Harbor agent termination"):
        summary.load_run("harbor", harbor, expected, manifest)


def test_harbor_breaker_cannot_bypass_marker_or_verifier(tmp_path, manifest):
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    expected = {t["id"]: t for t in manifest["tasks"]}
    trial = harbor / "frontend-input"
    marker = trial / "exception.txt"
    marker.write_text("some other traceback")
    with pytest.raises(ValueError, match="Unmatched Harbor trial exception file"):
        summary.load_run("harbor", harbor, expected, manifest)
    edit(trial / "result.json", exception_info=SCORED_EXIT)
    write_transcript(trial, [REFILL])
    with pytest.raises(ValueError, match="Unmatched Harbor trial exception file"):
        summary.load_run("harbor", harbor, expected, manifest)
    marker.write_text(SCORED_EXIT["exception_traceback"])
    edit(trial / "result.json", verifier_result={"rewards": {"reward": 0.01}})
    with pytest.raises(ValueError, match="differs from verifier metrics"):
        summary.load_run("harbor", harbor, expected, manifest)


def test_harbor_cannot_assert_breaker_in_verifier_metrics_alone(tmp_path, manifest):
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    edit(harbor / "frontend-input/verifier/metrics.json", agent_termination="rapid_refill_breaker")
    expected = {t["id"]: t for t in manifest["tasks"]}
    with pytest.raises(ValueError, match="termination evidence disagree"):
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


@pytest.mark.parametrize(
    ("split", "count", "rounds"),
    [("pilot", 5, 1), ("pilot", 5, 3), ("parity", 10, 3), ("historical-10", 10, 1)],
)
def test_cli_uses_packaged_manifest(tmp_path, split, count, rounds):
    manifest = json.loads(summary.MANIFEST.read_text())
    tasks = manifest["tasks"]
    if split == "pilot":
        tasks = [row for row in tasks if row["id"] in manifest["pilot_ids"]]
    args = [sys.executable, SCRIPT, "--split", split]
    for i in range(rounds):
        original = write_run(tmp_path / f"native-{i}", "original", tasks, 1)
        harbor = write_run(tmp_path / f"harbor-{i}", "harbor", tasks, 1)
        args.extend(["--original", original, "--harbor", harbor])
    result = subprocess.run(args, check=True, capture_output=True, text=True)
    report = json.loads(result.stdout)
    assert len(report["tasks"]) == count
    assert report["runs_per_side"] == rounds
    for side in ("original", "harbor"):
        assert report["overall"][side]["runs"] == [1] * rounds
    expected_match = True if split != "pilot" and rounds == 3 else None
    assert report["formal_range_match"] is expected_match
    assert report["split"] == ("pilot" if split == "pilot" else "parity")
    if split != "pilot":
        assert sum(row["prototypes"] for row in report["levels"].values()) == 47
        assert sum(row["functional_cases"] for row in report["levels"].values()) == 56
    else:
        assert sum(row["prototypes"] for row in report["levels"].values()) == 26
        assert sum(row["functional_cases"] for row in report["levels"].values()) == 41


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
        ({"id": "not-a-uuid"}, "invalid Harbor trial ID"),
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
                    "agent": {
                        "name": "claude-code",
                        "model_name": "coding-fixture",
                        "env": CLEARED_HARBOR_ALIASES,
                    },
                    "environment": {"type": "docker", "override_memory_mb": 8192},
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


@pytest.mark.parametrize("change_case", [False, True])
def test_rejects_same_harbor_trial_under_a_second_round_name(tmp_path, manifest, change_case):
    originals = [
        write_run(tmp_path / f"o{i}", "original", manifest["tasks"], 0.5) for i in range(2)
    ]
    harbors = [write_run(tmp_path / f"h{i}", "harbor", manifest["tasks"], 0.5) for i in range(2)]
    path = Path("frontend-input/result.json")
    prior_id = summary.read_json(harbors[0] / path)["id"]
    edit(harbors[1] / path, id=prior_id.upper() if change_case else prior_id)
    with pytest.raises(ValueError, match="repeated Harbor trial ID"):
        summary.summarize("parity", originals, harbors, manifest)


def remove_field(path, field):
    value = summary.read_json(path)
    del value[field]
    path.write_text(json.dumps(value))


def write_session(folder, task_id, **changes):
    session = {
        "source": "claude-code",
        "session_id": str(uuid4()),
        "task_id": task_id,
        "run_sha256": hashlib.sha256((folder / "run.json").read_bytes()).hexdigest(),
        "metrics_sha256": hashlib.sha256((folder / "metrics.json").read_bytes()).hexdigest(),
        **changes,
    }
    path = folder / "native-session.json"
    path.write_text(json.dumps(session))
    return path


def legacy_task(root, task_id):
    folder = root / "metrics" / task_id
    for path in (folder / "run.json", folder / "metrics.json"):
        remove_field(path, "run_id")
    return folder


def test_legacy_pilot_sessions_count_once_in_first_formal_round(tmp_path, manifest):
    originals = [
        write_run(tmp_path / f"o{i}", "original", manifest["tasks"], 0.25, per_task=True)
        for i in range(3)
    ]
    harbors = [write_run(tmp_path / f"h{i}", "harbor", manifest["tasks"], 0.5) for i in range(3)]
    used = ["frontend/input", "webpage/one"]
    raw = {}
    for task_id in used:
        folder = legacy_task(originals[0], task_id)
        if task_id == "frontend/input":
            edit(
                folder / "metrics.json",
                status="deployment_failed",
                success=False,
                prototypes={"page0": 0},
                function={"workflow_0:test_case_0": 0},
            )
        write_session(folder, task_id)
        raw.update({path: path.read_bytes() for path in folder.glob("*.json")})
    report = summary.summarize("parity", originals, harbors, manifest)
    assert report["runs_per_side"] == 3
    assert report["generation"]["native_tasks_with_session_id"] == used
    assert "native_tasks_without_run_id" not in report["generation"]
    assert report["deployment_failures"]["original"][0] == ["frontend/input"]
    assert all(path.read_bytes() == contents for path, contents in raw.items())

    # The pilot itself can validate a supplied session, while also reporting older
    # original receipts for which no session sidecar was supplied.
    tasks = [t for t in manifest["tasks"] if t["id"] in manifest["pilot_ids"]]
    pilot = write_run(tmp_path / "pilot", "original", tasks, 0.25, per_task=True)
    harbor = write_run(tmp_path / "hp", "harbor", tasks, 0.5)
    write_session(legacy_task(pilot, used[0]), used[0])
    legacy_task(pilot, used[1])
    result = summary.summarize("pilot", [pilot], [harbor], manifest)
    assert result["generation"]["native_tasks_with_session_id"] == used[:1]
    assert result["generation"]["native_tasks_without_run_id"] == used[1:]


@pytest.mark.parametrize(
    "changes",
    [
        {"source": "other"},
        {"task_id": "website/shop"},
        {"session_id": "invalid"},
        {"session_id": "00000000-0000-0000-0000-000000000000"},
        {"session_id": "c84b55d0-90ec-11ef-a4be-0242ac120002"},
        {"metrics_sha256": "0" * 64},
        {"run_sha256": "1" * 64},
        {"metrics_sha256": None},
        {"run_sha256": []},
        {"extra": True},
    ],
)
def test_rejects_invalid_native_session_evidence(tmp_path, manifest, changes):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5, per_task=True)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    task_id = "frontend/input"
    folder = legacy_task(original, task_id)
    path = write_session(folder, task_id)
    edit(path, **changes)
    with pytest.raises(ValueError, match="session|Claude Code"):
        summary.summarize("parity", [original], [harbor], manifest)


@pytest.mark.parametrize("target", ["run.json", "metrics.json"])
def test_session_hash_checks_original_bytes_and_rejects_mixed_run_ids(tmp_path, manifest, target):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5, per_task=True)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    task_id = "frontend/input"
    folder = legacy_task(original, task_id)
    write_session(folder, task_id)
    artifact = folder / target
    artifact.write_bytes(artifact.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        summary.summarize("parity", [original], [harbor], manifest)
    edit(artifact, run_id=str(uuid4()))
    write_session(folder, task_id)
    with pytest.raises(ValueError, match="conflicts|differs from its receipt"):
        summary.summarize("parity", [original], [harbor], manifest)


@pytest.mark.parametrize(
    "round_number,task_id", [(1, "webpage/three"), (2, "webpage/one"), (3, "frontend/input")]
)
def test_session_scope_is_first_formal_round_and_frozen_pilot(
    tmp_path, manifest, round_number, task_id
):
    originals = [
        write_run(tmp_path / f"o{i}", "original", manifest["tasks"], 0.5, per_task=True)
        for i in range(round_number)
    ]
    harbors = [
        write_run(tmp_path / f"h{i}", "harbor", manifest["tasks"], 0.5) for i in range(round_number)
    ]
    write_session(legacy_task(originals[-1], task_id), task_id)
    with pytest.raises(ValueError, match="Unexpected native session evidence"):
        summary.summarize("parity", originals, harbors, manifest)


def test_session_cannot_share_an_id_with_another_run_or_session(tmp_path, manifest):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5, per_task=True)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    task_id = "frontend/input"
    folder = legacy_task(original, task_id)
    other_task = "webpage/one"
    other = original / "metrics" / other_task
    prior_id = summary.read_json(other / "run.json")["run_id"]
    write_session(folder, task_id, session_id=prior_id.upper())
    with pytest.raises(ValueError, match="repeated native run ID"):
        summary.summarize("parity", [original], [harbor], manifest)
    write_session(legacy_task(original, other_task), other_task, session_id=prior_id)
    with pytest.raises(ValueError, match="repeated native run ID"):
        summary.summarize("parity", [original], [harbor], manifest)


@pytest.mark.parametrize("location", ["batch", "orphan", "native_root", "harbor"])
def test_extraneous_session_evidence_is_rejected(tmp_path, manifest, location):
    original = write_run(
        tmp_path / "o", "original", manifest["tasks"], 0.5, per_task=location != "batch"
    )
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    folder = {
        "batch": original / "metrics/frontend/input",
        "orphan": original / "metrics/website/orphan",
        "native_root": original,
        "harbor": harbor / "frontend-input/verifier",
    }[location]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "native-session.json").write_text("{}")
    with pytest.raises(ValueError, match="Unexpected .*native session evidence"):
        summary.summarize("parity", [original], [harbor], manifest)


def test_legacy_session_cannot_substitute_for_an_immutable_image_id(tmp_path, manifest):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5, per_task=True)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    task_id = "webpage/one"
    folder = legacy_task(original, task_id)
    remove_field(folder / "run.json", "runtime_image_id")
    write_session(folder, task_id)
    with pytest.raises(ValueError, match="runtime_image_id"):
        summary.summarize("parity", [original], [harbor], manifest)


def test_mixed_pilot_reports_legacy_native_receipts_and_formal_requires_ids(tmp_path, manifest):
    manifest["pilot_ids"] = [t["id"] for t in manifest["tasks"]]
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5, per_task=True)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    folder = original / "metrics/frontend/input"
    for path in (folder / "run.json", folder / "metrics.json"):
        remove_field(path, "run_id")
    report = summary.summarize("pilot", [original], [harbor], manifest)
    assert report["generation"]["native_tasks_without_run_id"] == ["frontend/input"]
    with pytest.raises(ValueError, match="invalid native run ID"):
        summary.summarize("parity", [original], [harbor], manifest)
    with pytest.raises(ValueError, match="Expected pilot or parity split"):
        summary.summarize("formal", [original], [harbor], manifest)
    edit(folder / "metrics.json", run_id=str(uuid4()))
    with pytest.raises(ValueError, match="differs from its receipt"):
        summary.summarize("pilot", [original], [harbor], manifest)


@pytest.mark.parametrize("per_task", [False, True])
def test_rejects_reused_native_receipt_across_rounds(tmp_path, manifest, per_task):
    originals = [
        write_run(tmp_path / f"o{i}", "original", manifest["tasks"], 0.5, per_task=per_task)
        for i in range(2)
    ]
    harbors = [write_run(tmp_path / f"h{i}", "harbor", manifest["tasks"], 0.5) for i in range(2)]
    receipt = Path("metrics/frontend/input/run.json") if per_task else Path("run.json")
    run_id = summary.read_json(originals[0] / receipt)["run_id"].upper()
    edit(originals[1] / receipt, run_id=run_id)
    with pytest.raises(ValueError, match="repeated native run ID"):
        summary.summarize("parity", originals, harbors, manifest)


def test_native_metrics_must_belong_to_their_receipt(tmp_path, manifest):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    metric = original / "metrics/frontend/input/metrics.json"
    remove_field(metric, "run_id")
    with pytest.raises(ValueError, match="invalid native metric run ID"):
        summary.summarize("parity", [original], [harbor], manifest)
    edit(metric, run_id=str(uuid4()))
    with pytest.raises(ValueError, match="differs from its receipt"):
        summary.summarize("parity", [original], [harbor], manifest)


def test_formal_requires_consistent_immutable_native_image_ids(tmp_path, manifest):
    manifest["pilot_ids"] = [t["id"] for t in manifest["tasks"]]
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5, per_task=True)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    receipt = original / "metrics/website/shop/run.json"
    remove_field(receipt, "runtime_image_id")
    report = summary.summarize("pilot", [original], [harbor], manifest)
    assert report["generation"]["native_tasks_without_image_id"] == ["website/shop"]
    for digest in (None, "mutable-image:latest", "sha256:" + "1" * 64):
        if digest is not None:
            edit(receipt, runtime_image_id=digest)
        with pytest.raises(ValueError, match="runtime_image_id"):
            summary.summarize("parity", [original], [harbor], manifest)


OVERRIDES = {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "25", "API_TIMEOUT_MS": "720000"}


def apply_harbor_env(root, env):
    for path in root.glob("*/result.json"):
        receipt = summary.read_json(path)
        receipt["config"]["agent"]["env"] = {**CLEARED_HARBOR_ALIASES, **env}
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


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"ANTHROPIC_DEFAULT_FABLE_MODEL": ""},
        {"CLAUDE_CODE_SUBAGENT_MODEL": ""},
        {**CLEARED_HARBOR_ALIASES, "ANTHROPIC_DEFAULT_FABLE_MODEL": "legacy-model-fixture"},
        {**CLEARED_HARBOR_ALIASES, "CLAUDE_CODE_SUBAGENT_MODEL": None},
    ],
)
def test_harbor_model_aliases_are_explicit_for_formal_and_labeled_for_pilot(
    tmp_path, manifest, env
):
    for split in ("pilot", "parity"):
        tasks = [
            t for t in manifest["tasks"] if split == "parity" or t["id"] in manifest["pilot_ids"]
        ]
        original = write_run(tmp_path / f"o-{split}", "original", tasks, 1)
        harbor = write_run(tmp_path / f"h-{split}", "harbor", tasks, 1)
        trial = harbor / "website-shop/result.json"
        config = summary.read_json(trial)["config"]
        config["agent"]["env"] = env
        edit(trial, config=config)
        if split == "parity":
            with pytest.raises(ValueError, match="must explicitly clear both model aliases"):
                summary.summarize(split, [original], [harbor], manifest)
        else:
            report = summary.summarize(split, [original], [harbor], manifest)
            assert report["generation"]["harbor_model_aliases_explicitly_cleared"] is False
            assert report["generation"]["harbor_tasks_without_cleared_model_aliases"] == [
                "website/shop"
            ]
            assert any("scores are diagnostic" in warning for warning in report["warnings"])
            assert "legacy-model-fixture" not in json.dumps(report)


def recovery_fixture(tmp_path, manifest, *, change=None, deployment_failed=False):
    """Separate the pre-authorized generation, source image of the files and fresh evaluation."""
    from datetime import datetime

    task_id = "website/shop"
    original = write_run(tmp_path / "native", "original", manifest["tasks"], 0, per_task=True)
    harbor = write_run(tmp_path / "harbor", "harbor", manifest["tasks"], 0.5)
    folder = original / "metrics" / task_id
    storage = folder / "recovery"
    storage.mkdir()
    gen = summary.read_json(folder / "run.json")
    gen.update(
        website_user="website (uid 1000)",
        judge_working_directory="/workspace",
        readiness={"deadline_sec": 600},
        coding_env_overrides={},
    )
    new_id = str(uuid4())

    def write(name, data, directory=storage):
        if change and change[0] == name:
            change[1](data)
        raw = json.dumps(data).encode()
        (directory / name).write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def stamp(n):
        return datetime.fromtimestamp(n, UTC).replace(tzinfo=None).isoformat()

    identity = {
        "project": "shop",
        "task_type": "website",
        "framework": "claude_code",
        "model": "coding-fixture",
    }
    base = 1_740_000_000
    gen_sha = write("run.json", gen, folder)
    source_sha = write(
        "generation-result.json",
        dict(
            **identity,
            name="shop",
            status="success",
            retry_count=0,
            attempt_count=1,
            start_time=stamp(base),
            end_time=stamp(base + 10),
            conversation=[{"type": "result", "subtype": "success", "is_error": False}],
        ),
    )
    status = "error" if deployment_failed else "success"
    new_result = dict(
        **identity, status=status, start_time=stamp(base + 70), end_time=stamp(base + 80)
    )
    if deployment_failed:
        new_result["error"] = "Service failed to start: port 3000 not available"
    old_sha = write(
        "prior-evaluation-result.json",
        dict(
            **identity,
            status="success",
            start_time=stamp(base + 12),
            end_time=stamp(base + 40),
        ),
    )
    eval_sha = write(
        "evaluation-run.json",
        {**gen, "run_id": new_id, "mode": "frozen_candidate", "coding_env_overrides": {}},
    )
    result_sha = write("evaluation-result.json", new_result)
    tree = {
        "entries": [
            {"path": "results", "type": "dir", "mode": 493},
            {"path": "results/shop.json", "type": "file", "mode": 420, "sha256": source_sha},
            {"path": "start.sh", "type": "file", "mode": 493, "sha256": "1" * 64},
        ]
    }
    tree_sha = write("source-tree.json", tree)
    replay_sha = write("replay-tree.json", tree)
    incident_sha = write(
        "incident.json",
        {
            "time": base + 30,
            "trials": {
                "first": {
                    "task": task_id,
                    "side": "original",
                    "phase": "grading",
                    "metric_present_at_hold": False,
                    "when": base + 20,
                    "new_label": "second",
                }
            },
        },
    )
    metrics = summary.read_json(folder / "metrics.json")
    metrics.update(
        run_id=new_id,
        deployment="ready",
        workflow_events=[
            {"workflow": 0, "captured": ["page0"], "scored": ["page0"]},
            {"workflow": 1, "captured": [], "scored": []},
        ],
        function={k: 0 for k in metrics["function"]},
    )
    if deployment_failed:
        metrics.update(
            status="deployment_failed",
            success=False,
            deployment="service_not_ready",
            workflow_events=[],
        )
    metrics_sha = write("metrics.json", metrics, folder)
    authorization = write(
        "authorization.json",
        {
            "task_id": task_id,
            "round": 1,
            "source_label": "first",
            "evaluation_label": "second",
            "generation_id": gen["run_id"],
            "incident_sha256": incident_sha,
            "generation_run_sha256": gen_sha,
            "generation_result_sha256": source_sha,
            "prior_evaluation_result_sha256": old_sha,
            "source_tree_sha256": tree_sha,
            "runner_sha256": "2" * 64,
            "authorized_at": base + 50,
            "timezone": "UTC",
        },
    )
    write(
        "evaluation-link.json",
        {
            "evaluation_label": "second",
            "evaluation_id": new_id,
            "evaluation_run_sha256": eval_sha,
            "metrics_sha256": metrics_sha,
            "evaluation_result_sha256": result_sha,
            "replay_tree_sha256": replay_sha,
            "runner_sha256": "2" * 64,
            "started_at": base + 60,
            "finished_at": base + 90,
        },
    )
    return original, harbor, storage, {authorization: eval_sha}


@pytest.mark.parametrize("deployment_failed", [False, True])
def test_recovered_full_evaluation_counts_one_generation_and_records_both_ids(
    tmp_path, manifest, deployment_failed
):
    original, harbor, storage, pins = recovery_fixture(
        tmp_path, manifest, deployment_failed=deployment_failed
    )
    before = {p: p.read_bytes() for p in storage.parent.rglob("*.json")}
    report = summary.summarize("parity", [original], [harbor], manifest, native_recovery_pins=pins)
    assert report["runs_per_side"] == 1
    [event] = report["generation"]["native_evaluation_recoveries"]
    assert event["generation_id"] == summary.read_json(storage.parent / "run.json")["run_id"]
    assert event["evaluation_id"] == summary.read_json(storage.parent / "metrics.json")["run_id"]
    assert event["evaluation_id"] != event["generation_id"]
    assert report["tasks"]["website/shop"]["score"]["original"]["runs"] == [0]
    assert report["deployment_failures"]["original"] == (
        [["website/shop"]] if deployment_failed else [[]]
    )
    assert all(path.read_bytes() == raw for path, raw in before.items())


def test_recovery_requires_both_independent_pre_score_pins(tmp_path, manifest):
    original, harbor, storage, pins = recovery_fixture(tmp_path, manifest)
    approval, startup = next(iter(pins.items()))
    for incorrect in (
        {},
        {approval},
        {"0" * 64: startup},
        {approval: "0" * 64},
        {**pins, "0" * 64: startup},
    ):
        with pytest.raises(ValueError, match="recovery|startup receipt"):
            summary.summarize(
                "parity", [original], [harbor], manifest, native_recovery_pins=incorrect
            )
    artifact = storage / "generation-result.json"
    artifact.write_bytes(artifact.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        summary.summarize("parity", [original], [harbor], manifest, native_recovery_pins=pins)


@pytest.mark.parametrize(
    "change",
    [
        ("authorization.json", lambda d: d.update(round=2)),
        ("authorization.json", lambda d: d.update(generation_id=str(uuid4()))),
        ("authorization.json", lambda d: d.update(authorized_at=1_740_000_071)),
        ("incident.json", lambda d: d["trials"]["first"].update(phase="building")),
        ("incident.json", lambda d: d["trials"]["first"].update(metric_present_at_hold=True)),
        ("incident.json", lambda d: d["trials"]["first"].update(new_label="third")),
        ("generation-result.json", lambda d: d.update(status="failed")),
        ("generation-result.json", lambda d: d.update(end_time="2027-01-01T00:00:00")),
        ("generation-result.json", lambda d: d.update(attempt_count=2)),
        ("generation-result.json", lambda d: d["conversation"][0].update(is_error=True)),
        ("source-tree.json", lambda d: d["entries"][1].update(sha256="3" * 64)),
        ("replay-tree.json", lambda d: d["entries"][-1].update(mode=420)),
        ("evaluation-run.json", lambda d: d.update(mode="generation")),
        ("evaluation-run.json", lambda d: d.update(memory_mb=2000)),
        ("evaluation-run.json", lambda d: d.update(runtime_image_id="sha256:" + "4" * 64)),
        ("evaluation-run.json", lambda d: d.update(coding_env_overrides={"API_TIMEOUT_MS": "1"})),
        ("evaluation-result.json", lambda d: d.update(project="reference-solution")),
        ("evaluation-link.json", lambda d: d.update(runner_sha256="5" * 64)),
        ("evaluation-link.json", lambda d: d.update(evaluation_id=str(uuid4()))),
        ("metrics.json", lambda d: d.update(workflow_events=[])),
        ("metrics.json", lambda d: d.update(agent_termination="rapid_refill_breaker")),
    ],
)
def test_recovery_rejects_invalid_evidence_even_when_hashes_match(tmp_path, manifest, change):
    original, harbor, _, pins = recovery_fixture(tmp_path, manifest, change=change)
    with pytest.raises(ValueError, match="recovery"):
        summary.summarize("parity", [original], [harbor], manifest, native_recovery_pins=pins)


def test_recovery_ids_must_be_globally_distinct_from_harbor_and_future_generations(
    tmp_path, manifest
):
    original, harbor, storage, pins = recovery_fixture(tmp_path, manifest)
    harbor_trial = harbor / "website-shop/result.json"
    raw = harbor_trial.read_bytes()
    both = [
        summary.read_json(p)["run_id"]
        for p in (storage.parent / "run.json", storage / "evaluation-run.json")
    ]
    for reused in both:
        edit(harbor_trial, id=reused.upper())
        with pytest.raises(ValueError, match="repeated Harbor trial ID"):
            summary.summarize("parity", [original], [harbor], manifest, native_recovery_pins=pins)
    harbor_trial.write_bytes(raw)
    other_original = write_run(tmp_path / "o2", "original", manifest["tasks"], 0.8)
    other_harbor = write_run(tmp_path / "h2", "harbor", manifest["tasks"], 0.1)
    edit(other_original / "run.json", run_id=both[-1].upper())
    with pytest.raises(ValueError, match="repeated native run ID"):
        summary.summarize(
            "parity",
            [original, other_original],
            [harbor, other_harbor],
            manifest,
            native_recovery_pins=pins,
        )


def timeout_pair(tmp_path, manifest):
    original = write_run(tmp_path / "baseline", "original", manifest["tasks"], 0.5)
    harbor = write_run(tmp_path / "harbor", "harbor", manifest["tasks"], 0.5)
    trial = harbor / "frontend-input"
    trace = "AgentTimeoutError: Agent execution timed out after 1000.0 seconds\n"
    error = "Claude Code timed out after 1000s"
    edit(
        original / "metrics/frontend/input/metrics.json",
        agent_termination="agent_timeout",
        native_deadline={
            "error": error,
            "status": "timeout",
            "conversation": [],
            "attempt_count": 1,
            "retry_count": 0,
            "attempts_history": [{"attempt": 1, "error": error, "status": "timeout"}],
            "duration": 1003.0,
            "start_time": "2026-12-12T19:00:00",
            "end_time": "2026-12-12T19:16:43",
        },
    )
    edit(
        trial / "result.json",
        exception_info={
            **SCORED_EXIT,
            "exception_type": "AgentTimeoutError",
            "exception_message": "Agent execution timed out after 1000.0 seconds",
            "exception_traceback": trace,
        },
        agent_execution={
            "started_at": "2026-12-13T04:00:00Z",
            "finished_at": "2026-12-13T04:16:40Z",
        },
    )
    write_transcript(trial, [{"type": "assistant", "message": {"role": "assistant"}}])
    (trial / "exception.txt").write_text(trace)
    return original, harbor


def test_confirmed_timeout_retains_graded_rewards_but_flags_pair(tmp_path, manifest):
    original, harbor = timeout_pair(tmp_path, manifest)
    report = summary.summarize("parity", [original], [harbor], manifest)
    assert report["agent_terminations"] == {
        s: [{"frontend/input": "agent_timeout"}] for s in ("original", "harbor")
    }
    for side in ("original", "harbor"):
        assert report["tasks"]["frontend/input"]["score"][side]["runs"] == [0.75]
    coverage = report["grading_coverage"]["frontend"]
    assert coverage["both_graded"] == coverage["pairs_with_agent_stop"] == 1
    assert coverage["both_graded_without_agent_stop"] == 0


@pytest.mark.parametrize(
    "change",
    [
        "terminal",
        "api",
        "empty",
        "marker",
        "retry",
        "stamp",
        "limit",
        "wrong_error",
        "zero",
        "no_proof",
        "inconsistent",
    ],
)
def test_deadline_does_not_hide_incomplete_or_mismatched_evidence(tmp_path, manifest, change):
    original, harbor = timeout_pair(tmp_path, manifest)
    trial = harbor / "frontend-input"
    native = original / "metrics/frontend/input/metrics.json"
    result = trial / "result.json"
    record = summary.read_json(result)
    if change == "terminal":
        write_transcript(
            trial,
            [{"type": "assistant"}, {"type": "result", "subtype": "success", "is_error": False}],
        )
    if change == "api":
        write_transcript(trial, [{"type": "assistant", "api_error_status": 429}])
    if change == "empty":
        write_transcript(trial, [])
    if change == "marker":
        (trial / "exception.txt").unlink()
    if change == "retry":
        edit(
            result,
            exception_info={
                **record["exception_info"],
                "policy": {**SCORED_EXIT["policy"], "should_retry": True},
            },
        )
    if change == "stamp":
        edit(
            result,
            agent_execution={**record["agent_execution"], "finished_at": "2026-12-13T04:00:01Z"},
        )
    if change == "limit":
        edit(
            result,
            exception_info={
                **record["exception_info"],
                "exception_message": "Agent execution timed out after 998 seconds",
            },
        )
    if change == "wrong_error":
        edit(
            result,
            exception_info={**record["exception_info"], "exception_type": "VerifierTimeoutError"},
        )
    if change == "zero":
        edit(
            native, native_deadline={**summary.read_json(native)["native_deadline"], "duration": 0}
        )
    if change == "no_proof":
        edit(native, native_deadline=None)
    if change == "inconsistent":
        edit(native, agent_termination=None)
    with pytest.raises(ValueError):
        summary.summarize("parity", [original], [harbor], manifest)


@pytest.mark.parametrize(
    "change",
    [
        None,
        "nonzero_count",
        "missing_transfer",
        "prior_score",
        "different_failure",
        "too_short",
        "live_generation",
        "bad_attempt",
        "timing",
        "mode",
        "prior_evaluation",
    ],
)
def test_first_evaluation_after_confirmed_generation_timeout(tmp_path, manifest, change):
    from datetime import UTC, datetime

    original, harbor, storage, _ = recovery_fixture(tmp_path, manifest)

    def save(name, value):
        path = storage / name
        path.write_text(json.dumps(value))
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def stamp(value):
        return datetime.fromtimestamp(value, UTC).replace(tzinfo=None).isoformat()

    cutoff = 1_740_000_000
    source = summary.read_json(storage / "generation-result.json")
    error = "Claude Code timed out after 1000s"
    duration = 900 if change == "too_short" else 1002
    source.update(
        start_time=stamp(cutoff - duration),
        end_time=stamp(cutoff),
        duration=duration,
        status="success" if change == "live_generation" else "timeout",
        error=error,
        conversation=[],
        attempt_count=2 if change == "bad_attempt" else 1,
        attempts_history=[{"status": "timeout", "error": error, "attempt": 1}],
    )
    source_sha = save("generation-result.json", source)
    tree = summary.read_json(storage / "source-tree.json")
    tree["entries"][1]["sha256"] = source_sha
    tree_sha = save("source-tree.json", tree)
    save("replay-tree.json", tree)
    link = summary.read_json(storage / "evaluation-link.json")
    save("evaluation-link.json", {**link, "replay_tree_sha256": tree_sha})
    failure_sha = save(
        "generation-failure.json",
        {
            "id": "website/shop",
            "status": "infrastructure_error",
            "category": "workspace_transfer"
            if change == "different_failure"
            else "workflow_runner",
            "reason": "Native generation did not complete",
        },
    )
    incident = summary.read_json(storage / "incident.json")
    incident["trials"]["first"].update(
        phase="before_grading",
        confirmed_export=change != "missing_transfer",
        when=cutoff - 1 if change == "timing" else cutoff + 2,
        prior_judge_requests=int(change == "nonzero_count"),
        metric_present_at_hold=change == "prior_score",
    )
    authority = summary.read_json(storage / "authorization.json")
    authority.pop("prior_evaluation_result_sha256")
    if change != "prior_evaluation":
        (storage / "prior-evaluation-result.json").unlink()
    approval = save(
        "authorization.json",
        dict(
            authority,
            kind="arbitrary" if change == "mode" else "first_grade_after_timeout",
            generation_result_sha256=source_sha,
            source_tree_sha256=tree_sha,
            incident_sha256=save("incident.json", incident),
            generation_failure_sha256=failure_sha,
        ),
    )
    pins = {approval: link["evaluation_run_sha256"]}

    def report():
        return summary.summarize(
            "parity", [original], [harbor], manifest, native_recovery_pins=pins
        )

    if change:
        with pytest.raises(ValueError):
            report()
    else:
        result = report()
        assert result["agent_terminations"]["original"] == [{"website/shop": "agent_timeout"}]
        assert result["tasks"]["website/shop"]["score"]["original"]["runs"] == [0]
        [detail] = result["generation"]["native_evaluation_recoveries"]
        assert detail["kind"] == "first_grade_after_timeout"


@pytest.mark.parametrize(
    "fault", ["", "prior_grade", "wrong_name", "bad_time", "judge", "create", "wrong_failure"]
)
def test_native_creation_race_requires_independent_docker_evidence(tmp_path, manifest, fault):
    original, harbor, folder, old = recovery_fixture(tmp_path, manifest)
    base = 1_740_000_000
    auth = summary.read_json(folder / "authorization.json")
    incident = summary.read_json(folder / "incident.json")
    prior = summary.read_json(folder / "prior-evaluation-result.json")
    prior.update(status="error", error="Failed to create container")
    incident.update(
        time=base + 43,
        container="website_shop_claude_code_coding-fixture",
        events_ns={"die": (base + 11) * 10**9, "destroy": (base + 41) * 10**9},
    )
    incident["trials"]["first"].update(when=base + 42, prior_judge_requests=0)
    failure = {
        "id": "website/shop",
        "status": "infrastructure_error",
        "category": "workflow_runner",
        "reason": "Native evaluator or judge did not complete",
    }
    if fault == "prior_grade":
        prior.update(status="success", error=None)
    elif fault == "wrong_name":
        incident["container"] = "another-container"
    elif fault == "bad_time":
        incident["events_ns"]["destroy"] = (base + 35) * 10**9
    elif fault == "judge":
        incident["trials"]["first"]["prior_judge_requests"] = 1
    elif fault == "create":
        incident["events_ns"]["create"] = (base + 30) * 10**9
    elif fault == "wrong_failure":
        failure["id"] = "website/other"

    def put(name, value):
        raw = json.dumps(value).encode()
        (folder / name).write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    auth.update(
        kind="container_creation_failure",
        prior_evaluation_result_sha256=put("prior-evaluation-result.json", prior),
        incident_sha256=put("incident.json", incident),
        generation_failure_sha256=put("generation-failure.json", failure),
    )
    pins = {put("authorization.json", auth): next(iter(old.values()))}
    if fault:
        with pytest.raises(ValueError, match="native evaluation recovery"):
            summary.summarize("parity", [original], [harbor], manifest, native_recovery_pins=pins)
    else:
        report = summary.summarize(
            "parity", [original], [harbor], manifest, native_recovery_pins=pins
        )
        [recovery] = report["generation"]["native_evaluation_recoveries"]
        assert recovery["kind"] == "container_creation_failure"


@pytest.mark.parametrize("fault", ["", "native", "argv", "window", "output", "idle", "invalid"])
def test_coding_effort_and_explicit_cli_limits(tmp_path, manifest, fault):
    original = write_run(tmp_path / "o", "original", manifest["tasks"], 0.5)
    harbor = write_run(tmp_path / "h", "harbor", manifest["tasks"], 0.5)
    env = {"CLAUDE_CODE_EFFORT_LEVEL": "low"}
    edit(original / "run.json", coding_env_overrides={} if fault == "native" else env)
    env = dict(env)
    if fault == "invalid":
        env["CLAUDE_CODE_EFFORT_LEVEL"] = "untrusted-string"
    if fault == "window":
        env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = "100000"
    if fault == "output":
        env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = "32000"
    if fault == "idle":
        env["CLAUDE_STREAM_IDLE_TIMEOUT_MS"] = "300"
    apply_harbor_env(harbor, env)
    for path in harbor.glob("*/result.json"):
        receipt = summary.read_json(path)
        receipt["config"]["agent"]["kwargs"] = {
            "reasoning_effort": "high" if fault == "argv" else "low"
        }
        path.write_text(json.dumps(receipt))
    if fault:
        with pytest.raises(ValueError, match="effort|coding environment") as exc:
            summary.summarize("parity", [original], [harbor], manifest)
        assert "untrusted-string" not in str(exc.value)
    else:
        report = summary.summarize("parity", [original], [harbor], manifest)
        assert report["generation"]["coding_effort"] == "low"
