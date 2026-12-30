"""Offline controls for admissible grading evidence and deployment outcomes."""

import asyncio
import importlib.util
import json
import shlex
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from vision2web import metrics
from vision2web.sources import PACKAGE_DIR


@pytest.fixture
def verifier(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "metrics", metrics)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    spec = importlib.util.spec_from_file_location(
        "generated_verifier", PACKAGE_DIR / "task-template/tests/verify.py"
    )
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    root, workspace, logs = tmp_path / "tests", tmp_path / "workspace", tmp_path / "logs"
    project = root / "data/frontend/demo"
    (project / "prototypes").mkdir(parents=True)
    (project / "prototypes/main.jpg").write_bytes(b"reference")
    (project / "workflow.json").write_text('[{"content": [{}], "prototype": {"main": {}}}]')
    (root / "task.json").write_text(
        '{"id":"frontend/demo","level":"frontend","task_name":"demo","prototypes":["main.jpg"]}'
    )
    logs.mkdir()
    workspace.mkdir()
    for name, path in {
        "ROOT": root,
        "WORKSPACE": workspace,
        "LOGS": logs,
        "RESULTS": logs / "evaluation",
        "QA": logs / "qa",
    }.items():
        monkeypatch.setattr(verifier, name, path)
    monkeypatch.setenv("VISION2WEB_ENABLE_MODEL_GRADING", "1")
    monkeypatch.setenv("VISION2WEB_VISUAL_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("VISION2WEB_VISUAL_API_KEY", "visual-test-value")
    monkeypatch.setenv("VISION2WEB_FUNCTIONAL_API_KEY", "functional-test-value")
    return verifier


def zero_record(task, success):
    return {
        "id": task["id"],
        "level": task["level"],
        "success": success,
        "prototypes": {"main": 0},
        "function": {"workflow_0:test_case_0": 0},
    }


@pytest.mark.parametrize("missing", [True, False], ids=["missing-start", "service-unavailable"])
def test_genuine_deploy_failure_receives_zero(verifier, monkeypatch, missing):
    if missing:
        (verifier.WORKSPACE / "prototypes").mkdir()
        (verifier.WORKSPACE / "prototypes/main.jpg").write_bytes(b"reference")
    else:
        (verifier.WORKSPACE / "start.sh").touch()
        monkeypatch.setattr(verifier, "deploy", lambda: (Mock(), Mock()))
        monkeypatch.setattr(verifier, "wait_for_port", AsyncMock(return_value=False))
    monkeypatch.setattr(verifier, "read_original_scores", zero_record)
    no_judge = AsyncMock(side_effect=AssertionError("should not judge failed deployments"))
    monkeypatch.setattr(verifier, "evaluate", no_judge)
    asyncio.run(verifier.main())
    no_judge.assert_not_awaited()
    record = json.loads((verifier.LOGS / "metrics.json").read_text())
    assert record["status"] == "deployment_failed"
    assert record["deployment"] == ("missing_start_script" if missing else "service_not_ready")
    assert record["prototypes"] == {"main": 0}
    assert float((verifier.LOGS / "reward.txt").read_text()) == 0
    assert not (verifier.LOGS / "failure.json").exists()


@pytest.mark.parametrize("category", ["configuration", "workspace_transfer", "verifier_runtime"])
def test_failed_attempt_invalidates_old_scores(verifier, monkeypatch, category):
    if category == "configuration":
        monkeypatch.setenv("VISION2WEB_ENABLE_MODEL_GRADING", "0")
    elif category == "verifier_runtime":
        (verifier.ROOT / "task.json").unlink()
    for name in ("metrics.json", "reward.txt", "reward.json", "capture.json", "failure.json"):
        (verifier.LOGS / name).write_text("old attempt")
    (verifier.LOGS / "evaluation").mkdir()
    (verifier.LOGS / "evaluation/obsolete.json").touch()
    (verifier.LOGS / "functional-0.stdout").write_text("old workflow")
    with pytest.raises((RuntimeError, FileNotFoundError)):
        asyncio.run(verifier.main())
    assert {path.name for path in verifier.LOGS.iterdir() if path.is_file()} == {"failure.json"}
    assert not (verifier.LOGS / "evaluation/obsolete.json").exists()
    failure = json.loads((verifier.LOGS / "failure.json").read_text())
    assert (failure["status"], failure["category"]) == ("infrastructure_error", category)


@pytest.mark.parametrize(
    "mode,category",
    [
        ("valid-zero", None),
        ("off-grid", None),
        ("nonzero", "workflow_runner"),
        ("missing-verdict", None),
        ("malformed-verdict", None),
        ("nonstandard-verdict", None),
        ("missing-image", None),
        ("empty-visual", "visual_evidence"),
        ("invalid-visual", "visual_evidence"),
        ("unwritten-visual", "visual_evidence"),
        ("unscored-capture", None),
        ("unscored-capture-missing", None),
        ("unlisted-score", "visual_evidence"),
        ("missing-design", "prototype_inventory"),
        ("extra-design", "prototype_inventory"),
    ],
)
def test_full_scoring_requires_independent_evidence(verifier, monkeypatch, mode, category):
    (verifier.WORKSPACE / "start.sh").touch()
    monkeypatch.setattr(verifier, "deploy", lambda: (Mock(), Mock()))
    monkeypatch.setattr(verifier, "wait_for_port", AsyncMock(return_value=True))
    monkeypatch.setattr(verifier, "read_original_scores", zero_record)
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated-test-value")
    monkeypatch.setenv("IS_SANDBOX", "1")
    test_results = verifier.RESULTS / "test_results"
    scores = [] if mode == "empty-visual" else [{"score": True if mode == "invalid-visual" else 0}]
    if mode == "off-grid":
        scores = [{"score": 0.2}]
    tester = Mock()
    tester._build_workflow_prompt.return_value = "test workflow"
    project = verifier.ROOT / "data/frontend/demo"
    screenshots = {} if mode == "missing-image" else {"main": b"image"}
    if mode == "missing-design":
        (project / "prototypes/main.jpg").unlink()
    if mode == "extra-design":
        (project / "prototypes/unexpected.jpg").touch()
    if mode in ("unscored-capture", "unscored-capture-missing", "unlisted-score"):
        # Like 1daycloud, the workflow requests a capture without a matching design.
        workflow = project / "workflow.json"
        steps = json.loads(workflow.read_text())
        steps[0]["prototype"]["company"] = {"idx": 1}
        workflow.write_text(json.dumps(steps))
        if mode != "unscored-capture-missing":
            screenshots["company"] = b"unscored"
    tester._collect_results.return_value = {"screenshots": screenshots}

    async def gui(args, name, env, prompt):
        assert prompt == "test workflow" and prompt not in args
        assert env["ANTHROPIC_AUTH_TOKEN"] == "functional-test-value"
        assert "OPENAI_API_KEY" not in env and not any(k.startswith("VISION2WEB_") for k in env)
        path = test_results / "workflow_0/test_case_0/result.json"
        path.parent.mkdir(parents=True)
        if mode != "missing-verdict":
            payload = {
                "malformed-verdict": "?",
                "nonstandard-verdict": '{"result":"Passed"}',
            }.get(mode, '{"result":"Fail"}')
            path.write_text(payload)
        return 1 if mode == "nonzero" else 0

    async def visual(**kwargs):
        if not kwargs["actual_pages"]:
            return {}
        path = test_results / "prototypes/main_scores.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        if mode != "unwritten-visual":
            path.write_text(json.dumps(scores))
        if mode == "unlisted-score":
            return {"main": scores, "company": scores}
        return {"main": scores}

    fake_visual = SimpleNamespace(score_all_prototypes=AsyncMock(side_effect=visual))
    mock_modules = {
        "vision2web.core.utils": SimpleNamespace(
            build_claude_code_env=lambda url, key, model: {"ANTHROPIC_AUTH_TOKEN": key}
        ),
        "vision2web.evaluation.functional_tester": SimpleNamespace(
            FunctionalTester=lambda **kwargs: tester
        ),
        "vision2web.evaluation.visual_scorer": SimpleNamespace(
            VisualScorer=lambda **kwargs: fake_visual
        ),
    }
    for name, module in mock_modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(verifier, "command", gui)
    if category is None:
        asyncio.run(verifier.main())
        assert float((verifier.LOGS / "reward.txt").read_text()) == 0
        record = json.loads((verifier.LOGS / "metrics.json").read_text())
        assert record["status"] == "graded"
        if mode == "missing-image":
            assert record["workflow_events"][0]["missing_captures"] == ["main"]
            assert record["workflow_events"][0]["scored"] == []
        verdict_fields = {
            "missing-verdict": "missing_verdicts_blocked",
            "malformed-verdict": "unreadable_verdicts",
            "nonstandard-verdict": "nonstandard_verdicts",
        }
        if mode in verdict_fields:
            assert record["workflow_events"][0][verdict_fields[mode]] == [0]
        if mode in ("unscored-capture", "unscored-capture-missing"):
            (event,) = record["workflow_events"]
            assert event["captured"] == list(screenshots)
            assert event["missing_captures"] == ([] if "company" in screenshots else ["company"])
            assert event["scored"] == ["main"]
            assert fake_visual.score_all_prototypes.await_args.kwargs["actual_pages"] == screenshots
            assert "company" in tester._build_workflow_prompt.call_args.args[1]["prototype"]
    else:
        with pytest.raises(verifier.VerificationError):
            asyncio.run(verifier.main())
        assert not (verifier.LOGS / "reward.txt").exists()
        assert not (verifier.LOGS / "metrics.json").exists()
        assert json.loads((verifier.LOGS / "failure.json").read_text())["category"] == category
        if category in (
            "workflow_runner",
            "missing_screenshot",
            "prototype_inventory",
        ):
            fake_visual.score_all_prototypes.assert_not_awaited()


def test_static_capture_keeps_fsb_filename_in_one_argument(verifier, monkeypatch):
    command = AsyncMock(return_value=0)
    monkeypatch.setattr(verifier, "command", command)
    name = "Climate-related Risks"
    workflow = {"prototype": {name: {"fullpage": True}}}
    assert asyncio.run(verifier.capture_static(workflow, 3)) == 0
    args, _ = command.await_args.args
    (line,) = (
        line for line in args[2].splitlines() if line.startswith("playwright-cli screenshot")
    )
    path = verifier.RESULTS / "test_results/prototypes" / (name + "_actual.png")
    assert shlex.split(line.partition(" ||")[0]) == [
        "playwright-cli",
        "screenshot",
        "--full-page",
        f"--filename={path}",
    ]


@pytest.mark.parametrize("eventually_ready", [True, False])
def test_each_probe_has_a_deadline_even_for_background_services(
    verifier, monkeypatch, eventually_ready
):
    clock = [100.0]
    calls = []

    async def probe(*args, **kwargs):
        calls.append(float(args[args.index("--max-time") + 1]))
        assert "VISION2WEB_VISUAL_API_KEY" not in kwargs["env"]
        body = b"html" if len(calls) == 2 and eventually_ready else b""
        return SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(body, b"")))

    async def advance(seconds):
        clock[0] += seconds

    monkeypatch.setattr(verifier, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(
        verifier,
        "asyncio",
        SimpleNamespace(create_subprocess_exec=probe, sleep=advance, subprocess=asyncio.subprocess),
    )
    assert asyncio.run(verifier.wait_for_port(timeout=4)) is eventually_ready
    assert calls == [4.0, 1.0]


def test_static_capture_distinguishes_setup_and_page_errors(verifier, monkeypatch):
    command = AsyncMock(return_value=42)
    monkeypatch.setattr(verifier, "command", command)
    result = asyncio.run(verifier.capture_static({"prototype": {"home": {}}}, 0))
    assert result == 42
    script = command.await_args.args[0][-1].splitlines()
    assert script[1].endswith(" || exit 1") and script[2].endswith(" || exit 1")
    assert script[3].endswith(" || rc=42")


def test_website_global_npm_installs_stay_scoped_to_the_site(verifier, monkeypatch):
    """Only the website user can use the per-site package prefix."""
    account = SimpleNamespace(pw_uid=1000, pw_gid=1000)
    monkeypatch.setattr(verifier.pwd, "getpwnam", lambda name: account)
    monkeypatch.setattr(verifier.os, "chown", Mock())
    popen = Mock()
    monkeypatch.setattr(verifier.subprocess, "Popen", popen)
    _, log = verifier.deploy()
    log.close()
    command = popen.call_args.args[0]
    assert command[:6] == ["runuser", "-u", "website", "--", "env", "-i"]
    assert command[-2:] == ["bash", "start.sh"]
    site = dict(entry.split("=", 1) for entry in command[6:-2])
    assert set(site) == {"HOME", "NPM_CONFIG_PREFIX", "PATH", "LANG", "TZ"}
    assert site["NPM_CONFIG_PREFIX"] == site["HOME"] + "/.local"
    assert site["PATH"].split(":")[0] == site["NPM_CONFIG_PREFIX"] + "/bin"
    assert "NPM_CONFIG_PREFIX" not in popen.call_args.kwargs["env"]
    assert popen.call_args.kwargs["cwd"] == verifier.WORKSPACE
