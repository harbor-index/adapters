import importlib.util
import json
import math
from pathlib import Path
from unittest.mock import Mock

import pytest

from testprism.environments import TEMPLATE

spec = importlib.util.spec_from_file_location("testprism_replay", TEMPLATE / "tests/replay.py")
replay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(replay)


def test_stage_submission(tmp_path):
    source = tmp_path / "agent-tests"
    destination = tmp_path / "staging/agent-tests"
    assert not replay.stage_submission(tmp_path, destination)
    source.mkdir()
    assert not replay.stage_submission(tmp_path, destination)

    runner = source / "run-tests.sh"
    runner.write_text("#!/bin/bash\nexit 0\n")
    (source / "linked.sh").symlink_to(runner.name)
    assert replay.stage_submission(tmp_path, destination)
    assert (destination / runner.name).read_bytes() == runner.read_bytes()
    assert (destination / "linked.sh").readlink() == Path(runner.name)

    (tmp_path / "outside").touch()
    (source / "escape").symlink_to("../outside")
    with pytest.raises(replay.InvalidSubmission, match="escapes agent-tests"):
        replay.stage_submission(tmp_path, tmp_path / "unsafe")


def test_stage_task_keeps_bytes_and_stages_available_coverage(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "DATA", tmp_path / "data")
    monkeypatch.setattr(replay, "TESTPRISM", tmp_path / "upstream")
    key = "from-example/task"
    source = replay.DATA / "tasks" / key
    source.mkdir(parents=True)
    originals = {
        "Dockerfile": b"FROM debian\n", "run-tests.sh": b"#!/bin/bash\r\nexit 0\r\n",
        "docker-compose.yaml": b"services: {client: {build: .}}\n",
    }
    for name, data in originals.items():
        (source / name).write_bytes(data)
    dataset, task = replay.stage_task(key)
    assert dataset == replay.TESTPRISM / "verified_tasks/test-hardest-500"
    assert task == dataset / key
    assert {path.name: path.read_bytes() for path in task.iterdir()} == originals
    upstream_gold = dataset / "GOLD_CHANGE_COVERAGE_APPLICABILITY.jsonl"
    upstream_gold.write_bytes(b'{"task_key":"from-example/task"}\n')
    coverage = replay.DATA / "coverage"
    coverage.mkdir()
    (coverage / "TEST_ENTRY_INFERENCES.jsonl").write_bytes(b'{"task_key":"from-example/task"}\n')
    replay.stage_task(key)
    assert (dataset / "TEST_ENTRY_INFERENCES.jsonl").read_bytes() == (
        coverage / "TEST_ENTRY_INFERENCES.jsonl"
    ).read_bytes()
    assert upstream_gold.read_bytes() == b'{"task_key":"from-example/task"}\n'


def test_upstream_cli_arguments(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "DATA", tmp_path / "data")
    monkeypatch.setattr(replay, "LOGS", tmp_path)
    monkeypatch.setattr(replay, "TESTPRISM", tmp_path / "upstream")
    process = Mock()
    process.wait.return_value = process.poll.return_value = 0
    popen = Mock(return_value=process)
    monkeypatch.setattr(replay.subprocess, "Popen", popen)
    dataset, submission, output = (tmp_path / name for name in ("dataset", "submission", "output"))
    assert replay.run_testprism(dataset, "from-example/task", submission, output) == 0
    assert popen.call_args.args[0] == [
        str(replay.TESTPRISM / ".venv/bin/tb"), "testbench", "run",
        "--dataset-path", str(dataset), "--task-id", "from-example/task",
        "--patch-set-path", str(replay.DATA / "patch_sets"),
        "--agent-tests-path", str(submission), "--output-path", str(output),
        "--run-id", replay.RUN_ID, "--agent", "nop", "--n-concurrent", "1",
        "--n-attempts", "1", "--patch-concurrency", "1", "--no-rebuild",
    ]
    assert "env" not in popen.call_args.kwargs
    assert (tmp_path / "replay.log").exists()


@pytest.fixture
def trial():
    patches = [
        {"patch_id": "gold" if i == 0 else str(i), "failure_mode": "none",
         "label": "oracle_valid" if i < 5 else "oracle_invalid",
         "observed_status": "passed" if i < 5 else "failed"}
        for i in range(10)
    ]
    return {"is_resolved": True, "baseline_detected": True, "patch_results": patches,
            "gold_patch_coverage": {"status": "collected", "ratio": 0.75},
            "entry_coverage": {"status": "collected", "ratio": 1}}


def test_full_rewards(trial):
    assert replay.compute_rewards(trial) == {
        "reward": 1.0, "jsf": 1.0, "rar": 1.0, "var": 1.0, "irr": 1.0, "h": 1.0,
        "change_coverage": 0.75, "entry_coverage": 1.0,
    }


def test_partial_rewards_count_patch_errors_in_denominator(trial):
    trial["is_resolved"] = False
    trial["patch_results"][1]["failure_mode"] = "parse_error"
    trial["patch_results"][5]["observed_status"] = "passed"
    assert replay.compute_rewards(trial) == {
        "reward": 0.0, "jsf": 0.0, "rar": 1.0, "var": 0.75, "irr": 0.8,
        "h": pytest.approx(2 * 0.75 * 0.8 / (0.75 + 0.8)), "change_coverage": 0.75,
        "entry_coverage": 1.0,
    }


@pytest.mark.parametrize("invalid_ratio", [None, True, float("nan"), float("inf"), -(10**400), "1.0"])
def test_undefined_metrics_are_omitted(trial, invalid_ratio):
    trial["gold_patch_coverage"] = {"status": "failed", "ratio": 1}
    trial["entry_coverage"] = {"status": "collected", "ratio": invalid_ratio}
    metrics = replay.compute_rewards(trial)
    assert metrics.keys() == {"reward", "jsf", "rar", "var", "irr", "h"}
    assert all(type(value) in (int, float) and math.isfinite(value) for value in metrics.values())
    assert replay.compute_rewards({}) == {"reward": 0.0, "jsf": 0.0, "rar": 0.0}


def test_h_zero_when_both_rates_are_zero(trial):
    for patch in trial["patch_results"]:
        patch["failure_mode"] = "parse_error"
    rewards = replay.compute_rewards(trial)
    assert rewards["rar"] == rewards["var"] == rewards["irr"] == rewards["h"] == 0.0
    trial["patch_results"] = trial["patch_results"][:5]
    assert "irr" not in replay.compute_rewards(trial)
    assert "h" not in replay.compute_rewards(trial)


def test_record_trial_result_and_preserve_raw_logs(tmp_path, monkeypatch, trial):
    monkeypatch.setattr(replay, "LOGS", tmp_path)
    key = "from-example/task"
    result_path = tmp_path / "run" / key / "attempt/results.json"
    result_path.parent.mkdir(parents=True)
    trial.update(task_id=key, trial_name="attempt")
    result_path.write_text(json.dumps(trial, indent=4) + "\n")
    (tmp_path / "run/results.json").write_text(json.dumps({"results": [trial]}))
    (tmp_path / "run/run.log").write_text("upstream run log\n")
    replay.record_trial_result(replay.preserve_trial(tmp_path / "run", key), task_key=key)
    assert (tmp_path / "trial.json").read_bytes() == result_path.read_bytes()
    assert (tmp_path / "testprism.log").read_text() == "upstream run log\n"
    assert (tmp_path / "reward.txt").read_text() == "1\n"
    assert json.loads((tmp_path / "reward.json").read_bytes()) == replay.compute_rewards(trial)
    assert json.loads((tmp_path / "diagnostic.json").read_bytes()) == {"status": "scored", "task_key": key}


@pytest.mark.parametrize("invalid", [False, True])
@pytest.mark.parametrize("with_manifest", [False, True])
def test_missing_or_invalid_submission_writes_zero_rewards(tmp_path, monkeypatch, invalid, with_manifest):
    monkeypatch.setattr(replay, "DATA", tmp_path)
    monkeypatch.setattr(replay, "LOGS", tmp_path)
    (tmp_path / "workdir").write_text(str(tmp_path) + "\n")
    key = "from-example/task"
    (tmp_path / "task_key").write_text(key + "\n")
    expected = dict.fromkeys(("reward", "jsf", "rar", "var", "irr", "h"), 0.0)
    if with_manifest:
        manifest = tmp_path / "patch_sets" / key / "manifest.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"solutions": [
            {"id": "gold", "label": "oracle_valid"},
            {"id": "valid", "label": "oracle_valid"},
            {"id": "invalid", "label": "oracle_invalid"},
        ]}))
    if invalid:
        (tmp_path / "agent-tests").symlink_to(tmp_path)
    replay.replay()
    assert json.loads((tmp_path / "reward.json").read_bytes()) == expected
    assert (tmp_path / "reward.txt").read_text() == "0\n"
    status = json.loads((tmp_path / "diagnostic.json").read_bytes())["status"]
    assert status == ("invalid_submission" if invalid else "missing_submission")


def test_no_verdict_is_infrastructure_error(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "LOGS", tmp_path)
    monkeypatch.setattr(replay.signal, "signal", Mock())
    monkeypatch.setattr(replay, "replay", lambda: replay.record_trial_result({"is_resolved": None}))
    (tmp_path / "reward.txt").touch()
    (tmp_path / "reward.json").touch()
    assert replay.main() == 1
    assert not (tmp_path / "reward.json").exists()
    assert not (tmp_path / "reward.txt").exists()
    assert json.loads((tmp_path / "diagnostic.json").read_bytes())["status"] == "infrastructure_error"


def test_partial_reward_is_removed_when_write_fails(tmp_path, monkeypatch, trial):
    monkeypatch.setattr(replay, "LOGS", tmp_path)
    monkeypatch.setattr(replay, "replay", lambda: replay.record_trial_result(trial))
    write_text = Path.write_text

    def fail_scalar_write(path, *args, **kwargs):
        if path.name == "reward.txt":
            raise OSError("could not write scalar reward")
        return write_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_scalar_write)
    assert replay.main() == 1
    assert not (tmp_path / "reward.json").exists()
    assert json.loads((tmp_path / "diagnostic.json").read_bytes())["status"] == "infrastructure_error"


@pytest.mark.parametrize("patch_failure", [False, True])
def test_docker_startup_failure_is_not_scored(tmp_path, monkeypatch, trial, patch_failure):
    monkeypatch.setattr(replay, "LOGS", tmp_path)
    trial["is_resolved"] = False
    failed = trial["patch_results"][0] if patch_failure else trial
    failed["failure_mode"] = "docker_startup_error"
    monkeypatch.setattr(replay, "replay", lambda: replay.record_trial_result(trial))
    assert replay.main() == 1
    assert not (tmp_path / "reward.txt").exists()
    assert not (tmp_path / "reward.json").exists()
    diagnostic = json.loads((tmp_path / "diagnostic.json").read_bytes())
    assert diagnostic["status"] == "infrastructure_error"
    assert "docker_startup_error" in diagnostic["detail"]


@pytest.mark.parametrize("key", ["../escape", "from-example/../task", "from-example/task\0", r"from-example/a\b"])
def test_replay_rejects_unsafe_task_keys(key):
    with pytest.raises(ValueError, match="Invalid TestPrism key"):
        replay.task_relative_path(key)


def test_load_prebuilt_image(monkeypatch):
    monkeypatch.delenv("TESTPRISM_PREBUILT_IMAGE_REGISTRY", raising=False)
    assert not replay.load_prebuilt_image("tb__example__client")

    monkeypatch.setenv("TESTPRISM_PREBUILT_IMAGE_REGISTRY", "registry.example:5000/")
    run = Mock(return_value=Mock(returncode=1))
    monkeypatch.setattr(replay.subprocess, "run", run)
    assert not replay.load_prebuilt_image("tb__example__client")
    assert run.call_args.args[0] == ["docker", "pull", "registry.example:5000/tb__example__client:latest"]

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return Mock(returncode=0)

    monkeypatch.setattr(replay.subprocess, "run", fake_run)
    assert replay.load_prebuilt_image("tb__example__client")
    assert calls == [
        ["docker", "pull", "registry.example:5000/tb__example__client:latest"],
        ["docker", "tag", "registry.example:5000/tb__example__client:latest", "tb__example__client:latest"],
        ["docker", "rmi", "registry.example:5000/tb__example__client:latest"],
    ]
