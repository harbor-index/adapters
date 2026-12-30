"""Offline controls for native-run selection, evidence and infrastructure-error accounting."""

import asyncio
import os
import shutil
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

SPEC = spec_from_file_location(
    "original_runner", Path(__file__).parents[1] / "tools/run_original.py"
)
runner = module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def test_coding_overrides_preserve_upstream_settings_and_match_harbor():
    defaults = {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "200000", "ANTHROPIC_MODEL": "coder"}
    adapter = SimpleNamespace(build_claude_code_env=lambda **kwargs: defaults)
    runner.configure_coding_agent(adapter)
    assert adapter.build_claude_code_env(model="coder") == defaults | runner.CODING_ENV
    assert defaults.keys().isdisjoint(runner.CODING_ENV)
    yaml = (runner.ADAPTER / "run_vision2web_parity.yaml").read_text().split("verifier:")[0]
    assert "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE" not in runner.CODING_ENV
    assert "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE" not in yaml
    assert 'CLAUDE_CODE_AUTO_COMPACT_WINDOW: "200000"' in yaml
    for key, value in runner.CODING_ENV.items():
        assert f'      {key}: "{value}"' in yaml.splitlines()
    agent_env = yaml.split("    env:\n", 1)[1].splitlines()
    for alias in ("ANTHROPIC_DEFAULT_FABLE_MODEL", "CLAUDE_CODE_SUBAGENT_MODEL"):
        assert agent_env.count(f'      {alias}: ""') == 1
        assert alias not in adapter.build_claude_code_env(model="coder")


def test_native_bad_data_is_rejected_before_import_or_generation(tmp_path, monkeypatch):
    manifest = runner.read_json(runner.MANIFEST)
    task = manifest["pilot_ids"][0]
    (tmp_path / task).mkdir(parents=True)
    (tmp_path / task / "workflow.json").write_text("[]")
    monkeypatch.setattr(runner, "check_source", Mock())
    args = SimpleNamespace(
        split="pilot", task_id=[task], dataset_dir=tmp_path, upstream_dir=tmp_path
    )
    with pytest.raises(ValueError, match="Input files differ"):
        asyncio.run(runner.run(args))


def test_native_accepts_pinned_data_and_rejects_byte_changes(tmp_path):
    data = os.getenv("VISION2WEB_TEST_DATA")
    if not data:
        pytest.skip("Set VISION2WEB_TEST_DATA for the real-input comparison")
    ids = runner.read_json(runner.MANIFEST)["pilot_ids"]
    runner.check_inputs(Path(data), ids)
    task = ids[0]
    project = tmp_path / task
    shutil.copytree(Path(data) / task, project)
    runner.check_inputs(tmp_path, [task])
    workflow = project / "workflow.json"
    original = workflow.read_bytes()
    workflow.write_bytes(original + b" ")
    with pytest.raises(ValueError, match="Input files differ"):
        runner.check_inputs(tmp_path, [task])
    workflow.write_bytes(original)
    (project / "other.txt").symlink_to(workflow)
    with pytest.raises(ValueError, match="Unexpected symlink"):
        runner.check_inputs(tmp_path, [task])


def test_generation_requires_one_successful_terminal_event():
    ok = {"type": "result", "subtype": "success", "is_error": False}
    assert runner.completed_session([{"type": "assistant"}, ok])
    for events in (
        [],
        [ok, ok],
        [dict(ok, is_error=True)],
        [dict(ok, subtype="error")],
        [dict(ok, api_error_status=429)],
        [dict(ok, terminal_reason="rapid_refill_breaker")],
    ):
        assert not runner.completed_session(events)


CONTEXT_STOP = {
    "status": "failed",
    "error": "Claude Code exited with code 1",
    "conversation": [
        {
            "type": "result",
            "subtype": "success",
            "is_error": True,
            "terminal_reason": "rapid_refill_breaker",
            "api_error_status": None,
        }
    ],
}


def test_context_guard_requires_exact_exit_and_terminal_evidence():
    assert runner.stopped_on_context_refill(CONTEXT_STOP)
    event = CONTEXT_STOP["conversation"][0]
    for fields in (
        {"status": "success"},
        {"error": "Claude Code exited with code 2"},
        {"conversation": []},
        {"conversation": [event, event]},
        {"conversation": [dict(event, api_error_status=503)]},
        {"conversation": [{k: v for k, v in event.items() if k != "api_error_status"}]},
        {"conversation": [dict(event, terminal_reason="api_error")]},
        {"conversation": [dict(event, subtype="error")]},
        {"conversation": [dict(event, is_error=False)]},
    ):
        assert not runner.stopped_on_context_refill(CONTEXT_STOP | fields)


@pytest.mark.parametrize("copies", [[], [False], [None], [True, True]])
def test_unconfirmed_export_is_not_a_zero_score(copies):
    manager = Mock()
    copy = manager.copy_from_container = AsyncMock(side_effect=copies)

    async def generate(_):
        for _ in copies:
            await manager.copy_from_container(container_path="/workspace")
        return CONTEXT_STOP

    engine = SimpleNamespace(sandbox_manager=manager, run_single_project=generate)
    with pytest.raises(runner.TrialFailure, match="Unconfirmed native workspace transfer"):
        asyncio.run(runner.generate_project(engine, Mock()))
    assert manager.copy_from_container is copy


def test_selection_limits_explicit_ids_to_frozen_split():
    manifest = {
        "tasks": [{"id": "webpage/one"}, {"id": "frontend/two"}],
        "pilot_ids": ["webpage/one"],
        "reference_calibration_ids": ["website/ref"],
    }
    assert runner.task_selection(manifest, "pilot", None) == ["webpage/one"]
    assert runner.task_selection(manifest, "parity", None) == ["webpage/one", "frontend/two"]
    assert runner.task_selection(manifest, "parity", ["frontend/two"]) == ["frontend/two"]
    with pytest.raises(ValueError, match="selected frozen split"):
        runner.task_selection(manifest, "pilot", ["frontend/two"])
    assert runner.task_selection(manifest, "historical-10", ["frontend/two"]) == ["frontend/two"]
    assert runner.task_selection(manifest, "references", None) == ["website/ref"]
    for invalid in (["frontend/two"], ["webpage/one", "webpage/one"], ["../../foo"]):
        with pytest.raises(ValueError):
            runner.task_selection(manifest, "pilot", invalid)


def test_native_writer_binds_all_task_metrics_to_the_invocation(tmp_path, monkeypatch):
    ids = ["webpage/one", "frontend/two"]
    projects = dict.fromkeys(ids)
    args = SimpleNamespace(output_dir=tmp_path)
    monkeypatch.setattr(runner, "run_task", AsyncMock(return_value={"status": "graded"}))
    run_id = str(uuid4())
    asyncio.run(runner.run_selected(ids, projects, None, None, None, None, args, None, {}, run_id))
    for task_id in ids:
        assert runner.read_json(tmp_path / "metrics" / task_id / "metrics.json") == {
            "status": "graded",
            "run_id": run_id,
        }


def test_frozen_candidate_excludes_old_grades(tmp_path):
    source, dest = tmp_path / "ref", tmp_path / "work"
    source.mkdir()
    (source / "start.sh").write_text("exit 0")
    (source / "test_results").mkdir()
    (source / "evaluation_result.json").write_text("{}")
    runner.copy_candidate(source, dest)
    assert {p.name for p in dest.iterdir()} == {"start.sh"}
    (source / "outside").symlink_to("../other")
    with pytest.raises(ValueError, match="external symlink"):
        runner.copy_candidate(source, dest)


def test_visual_and_functional_evidence(tmp_path):
    workflow = [
        {
            "content": [{"validations": []}, {"validations": ["present"]}],
            "prototype": {"desktop": {}},
        }
    ]
    scores = [{"score": 0}]
    root = tmp_path / "test_results"
    runner.write_json(root / "workflow_0/test_case_0/result.json", {"result": "Pass"})
    runner.write_json(root / "workflow_0/test_case_1/result.json", {"result": "Blocked"})
    image = root / "prototypes/desktop_actual.png"
    image.parent.mkdir()
    image.write_bytes(b"test image")
    score_file = root / "prototypes/desktop_scores.json"
    runner.write_json(score_file, scores)
    observations = {0: ({"desktop"}, {"desktop": scores})}
    assert runner.validate_scores(tmp_path, workflow, observations)[0]["scored"] == ["desktop"]
    runner.write_json(score_file, [{"score": 0.2}])
    off_grid = {0: ({"desktop"}, {"desktop": [{"score": 0.2}]})}
    assert runner.validate_scores(tmp_path, workflow, off_grid)[0]["scored"] == ["desktop"]
    for invalid in ([], [{"score": True}], [{"score": -0.2}], [{"score": 1.1}], "bad"):
        runner.write_json(score_file, invalid)
        with pytest.raises(runner.TrialFailure):
            runner.validate_scores(tmp_path, workflow, {0: ({"desktop"}, {"desktop": invalid})})
    image.unlink()
    with pytest.raises(runner.TrialFailure, match="screenshot"):
        runner.validate_scores(tmp_path, workflow, observations)
    score_file.unlink()
    (root / "workflow_0/test_case_1/result.json").unlink()
    (event,) = runner.validate_scores(tmp_path, workflow, {0: (set(), {})})
    assert event["missing_captures"] == ["desktop"]
    assert event["missing_verdicts_blocked"] == [1]
    with pytest.raises(runner.TrialFailure, match="not invoked"):
        runner.validate_scores(tmp_path, workflow, {})


def test_verdict_diagnostics_do_not_rewrite_or_reject_cases(tmp_path):
    workflow = {"content": [{}, {"validations": ["first"]}, {"validations": ["second"]}]}
    root = tmp_path / "test_results/workflow_0"
    payloads = ["?", '{"result":"Passed"}', '{"result":"Unclear"}']
    for i, payload in enumerate(payloads):
        path = root / f"test_case_{i}/result.json"
        path.parent.mkdir(parents=True)
        path.write_text(payload)

    (event,) = runner.validate_scores(tmp_path, [workflow], {0: (set(), {})})
    assert event["unreadable_verdicts"] == [0]
    assert event["nonstandard_verdicts"] == [1, 2]
    assert event["missing_verdicts_blocked"] == []
    for i, payload in enumerate(payloads):
        assert (root / f"test_case_{i}/result.json").read_text() == payload


def test_trace_scrubbing_before_both_native_writers():
    engine = Mock()
    original_save_logs, original_save_result = engine._save_logs, engine._save_result
    evaluator = Mock()
    original_eval_result = evaluator._save_evaluation_result
    runner.redact_native_traces(engine, evaluator, ["credential-placeholder"])
    evaluator._save_evaluation_result({"error": "credential-placeholder"})
    original_eval_result.assert_called_once_with({"error": "[redacted]"})
    engine._save_logs("work", ["credential-placeholder"])
    engine._save_result("work", {"conversation": [{"text": "saw credential-placeholder"}]})
    original_save_logs.assert_called_once_with("work", ["[redacted]"])
    original_save_result.assert_called_once_with(
        "work", {"conversation": [{"text": "saw [redacted]"}]}
    )


DEADLINE = {
    "status": "timeout",
    "conversation": [],
    "attempt_count": 1,
    "retry_count": 0,
    "start_time": "2026-12-13T12:00:00",
    "end_time": "2026-12-13T12:00:34",
    "duration": 34,
    "error": "Claude Code timed out after 30s",
    "attempts_history": [
        {"attempt": 1, "status": "timeout", "error": "Claude Code timed out after 30s"}
    ],
}


@pytest.mark.parametrize(
    "generation,has_script,evaluation,expected",
    [
        ({"status": "failed", "error": runner.NO_START}, False, None, "missing_start_script"),
        (CONTEXT_STOP, False, None, "missing_start_script"),
        (DEADLINE, False, None, "missing_start_script"),
        (DEADLINE, True, {"status": "error", "error": runner.DEPLOY_TIMEOUT}, "service_not_ready"),
        (DEADLINE | {"status": "failed"}, False, None, "failure"),
        (DEADLINE | {"error": "connection timeout"}, False, None, "failure"),
        (DEADLINE | {"attempts_history": []}, False, None, "failure"),
        (DEADLINE | {"duration": 1}, False, None, "failure"),
        (DEADLINE | {"attempt_count": 2}, False, None, "failure"),
        (DEADLINE | {"retry_count": 1}, False, None, "failure"),
        (DEADLINE | {"conversation": [{"type": "error"}]}, True, None, "failure"),
        (
            CONTEXT_STOP,
            True,
            {"status": "error", "error": runner.DEPLOY_TIMEOUT},
            "service_not_ready",
        ),
        (CONTEXT_STOP | {"error": "generation unavailable"}, False, None, "failure"),
        ({"status": "error", "error": runner.NO_START}, False, None, "failure"),
        (
            {"status": "success"},
            True,
            {"status": "error", "error": runner.DEPLOY_TIMEOUT},
            "service_not_ready",
        ),
        ({"status": "failed", "error": "model unavailable"}, False, None, "failure"),
        (
            {
                "status": "failed",
                "error": runner.NO_START,
                "conversation": [{"type": "result", "is_error": True}],
            },
            False,
            None,
            "failure",
        ),
        ({"status": "success"}, False, None, "failure"),
        ({"status": "skipped"}, False, None, "failure"),
        (
            {"status": "success"},
            True,
            {"status": "error", "error": "container unavailable"},
            "failure",
        ),
    ],
)
def test_native_failure_classification(tmp_path, generation, has_script, evaluation, expected):
    generation = {
        "conversation": [{"type": "result", "subtype": "success", "is_error": False}],
        **generation,
    }
    if has_script:
        (tmp_path / "start.sh").write_text("exit 0")
    inference = Mock()
    inference._get_project_workspace.return_value = tmp_path
    inference.sandbox_manager.copy_from_container = AsyncMock(return_value=True)

    async def generate(_):
        await inference.sandbox_manager.copy_from_container(container_path="/workspace")
        return generation

    inference.run_single_project = generate
    evaluator = Mock()
    evaluator.discover_result_projects.return_value = [{"name": "one"}]
    evaluator.evaluate_single_project = AsyncMock(return_value=evaluation)
    analyzer = Mock()
    analyzer._get_prototype_scores.return_value = {"desktop": 0}
    analyzer._get_function_scores.return_value = {}
    config = SimpleNamespace(
        inference=SimpleNamespace(model="coder"),
        results_dir=tmp_path,
        datasets_dir=tmp_path,
        evaluation=SimpleNamespace(visual_model="v", functional_model="f"),
    )
    trial = runner.run_task(
        "webpage/one",
        Mock(),
        config,
        inference,
        evaluator,
        analyzer,
        SimpleNamespace(candidate_dir=None, timeout=30),
        runner.WorkflowErrors(),
        {},
    )
    if expected == "failure":
        with pytest.raises(runner.TrialFailure):
            asyncio.run(trial)
    else:
        row = asyncio.run(trial)
        assert (row["status"], row["deployment"], row["success"]) == (
            "deployment_failed",
            expected,
            False,
        )
        assert row["prototypes"] == {"desktop": 0}
        assert evaluator.evaluate_single_project.await_count == int(has_script)
        if generation == DEADLINE:
            assert row["agent_termination"] == "agent_timeout"
            assert row["native_deadline"] == DEADLINE
        elif generation == CONTEXT_STOP:
            assert row["agent_termination"] == "rapid_refill_breaker"
        else:
            assert "agent_termination" not in row


def test_native_deployment_setup_is_evaluation_only(monkeypatch):
    evaluator = SimpleNamespace(sandbox_manager=Mock())
    evaluator.sandbox_manager.get_container_id.return_value = "fake-container"
    upstream_start = AsyncMock(return_value=True)
    evaluator.sandbox_manager.start_container = upstream_start
    proc = SimpleNamespace(communicate=AsyncMock(), returncode=0)
    fake_docker = AsyncMock(return_value=proc)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_docker)
    runner.match_website_deployment(evaluator)
    assert asyncio.run(evaluator.sandbox_manager.start_container("work"))
    upstream_start.assert_awaited_once_with("work")
    assert fake_docker.call_args.args == ("docker", "exec", "-i", "fake-container", "sh", "-s")
    source = proc.communicate.call_args.args[0].decode()
    assert source.index("mv -f") < source.index("exec runuser -u website -- env -i")
    assert "LANG=en_US.UTF-8 TZ=UTC bash start.sh" in source
    assert "NPM_CONFIG_PREFIX=/home/website/.local " in source
    assert "PATH=/home/website/.local/bin:/usr/local/sbin:" in source
    assert "chmod 1777 ." in source and "install -d -m 0700 test_results" in source
    assert "/logs/verifier/qa" in source


def test_only_judge_commands_change_working_directory():
    original = SimpleNamespace(create_subprocess_exec=AsyncMock(), subprocess=asyncio.subprocess)
    module = SimpleNamespace(asyncio=original)
    cmd = ("docker", "exec", "-w", "/workspace")
    copy = ("docker", "cp", "trial:/workspace/test_results", "outputs")
    with runner.judge_working_directory(module):
        for args in (
            ("trial", "claude", "--print", "-p", "write results to /workspace/test_results"),
            ("trial", "bash", "-c", "playwright-cli screenshot --filename=/workspace/test.png"),
        ):
            asyncio.run(
                module.asyncio.create_subprocess_exec(*cmd, *args, stdout=asyncio.subprocess.PIPE)
            )
            original.create_subprocess_exec.assert_awaited_with(
                *cmd[:3], "/logs/verifier/qa", *args, stdout=asyncio.subprocess.PIPE
            )
        asyncio.run(module.asyncio.create_subprocess_exec(*copy))
        original.create_subprocess_exec.assert_awaited_with(*copy)
    assert module.asyncio is original
    with (
        pytest.raises(runner.TrialFailure, match="Unexpected upstream judge command"),
        runner.judge_working_directory(module),
    ):
        asyncio.run(module.asyncio.create_subprocess_exec("docker", "exec", "trial", "claude"))
    assert module.asyncio is original


def test_readiness_accepts_only_nonempty_response_and_caps_curl(monkeypatch):
    proc = SimpleNamespace(communicate=AsyncMock(return_value=(b"home", b"")), returncode=0)
    fake_docker = AsyncMock(return_value=proc)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_docker)
    assert asyncio.run(runner.bounded_readiness("fake-container"))
    assert fake_docker.call_args.args[-5:] == (
        "--noproxy",
        "*",
        "--max-time",
        "5.000",
        "http://localhost:3000",
    )
    proc.communicate.return_value = (b"   ", b"")
    assert not asyncio.run(runner.bounded_readiness("fake-container", timeout=0.001))
    assert float(fake_docker.call_args.args[-2]) <= 0.001


def test_readiness_docker_errors_are_infrastructure(monkeypatch):
    proc = SimpleNamespace(communicate=AsyncMock(return_value=(b"", None)), returncode=127)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=proc))
    with pytest.raises(runner.TrialFailure, match="Could not run"):
        asyncio.run(runner.bounded_readiness("fake-container"))


def test_native_capture_failure_keeps_only_site_zeros():
    module = SimpleNamespace(
        asyncio=SimpleNamespace(create_subprocess_exec=AsyncMock(), subprocess=asyncio.subprocess)
    )
    run = module.asyncio.create_subprocess_exec
    script = (
        "rc=0\nplaywright-cli open http://localhost:3000 || exit 1\n"
        "playwright-cli resize 1024 768 || exit 1\nplaywright-cli screenshot x || rc=1\nexit $rc"
    )
    with runner.judge_working_directory(module):
        asyncio.run(
            module.asyncio.create_subprocess_exec(
                "docker", "exec", "-w", "/workspace", "trial", "bash", "-c", script
            )
        )
    assert run.await_args.args[-1] == script.replace(" || rc=1", " || rc=42")
    for code in (1, 42, 137):
        errors = runner.WorkflowErrors()
        errors.emit(
            Mock(
                getMessage=lambda code=code: (
                    f"Screenshot-only run exited with code {code}; some screenshots may be missing."
                )
            )
        )
        assert errors.failed is (code != 42)
