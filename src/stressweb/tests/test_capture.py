"""Exercise the generated recorder and verifier without browser or website dependencies."""
import asyncio
import importlib.util
import json
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest

from stressweb.adapter import PACKAGE

TEMPLATE = PACKAGE / "task-template"


def load_file(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def runtime(tmp_path):
    browser = TEMPLATE / "environment/browser"
    with patch.dict(sys.modules, {
        "web_actions": SimpleNamespace(ACTION_SPACE=[{"action_type": "RELOAD", "parameters": {}}]),
        "playwright_controller": SimpleNamespace(PlaywrightController=Mock()),
        "evaluator": SimpleNamespace(Evaluator=Mock()),
    }):
        sys.modules["action_input"] = load_file(browser / "action_input.py")
        service = load_file(browser / "service.py")
        score = load_file(TEMPLATE / "tests/score.py")
    session = service.Session("test", tmp_path, 3000, 5100)
    session.observation = AsyncMock(return_value={
        "page_info": {"url": session.frontend},
        "raw_dom": "<html></html>",
        "dom": "initial DOM",
        "timestamp": 1.0,
        "screenshot": "iVBORw0KGgpJRU5ErkJggg==",
    })
    asyncio.run(session.record(None, None))
    return session, score


def test_collector_waits_for_pending_action_and_prevents_later_writes(runtime):
    session, score = runtime

    async def race():
        started, finish = asyncio.Event(), asyncio.Event()

        async def execute(action):
            started.set()
            await finish.wait()
            return {"success": True}

        session.controller.execute_action = execute
        action = {"action_type": "RELOAD"}
        request = asyncio.create_task(session.call("/act", action))
        await started.wait()
        seal = asyncio.create_task(session.call("/seal", None))
        await asyncio.sleep(0)
        assert not seal.done()
        with pytest.raises(ValueError):
            score.verified_capture(session.directory)
        finish.set()
        await request
        assert await seal == {"sealed": True}
        assert score.verified_capture(session.directory)["steps"] == 1
        with pytest.raises(ValueError):
            await session.call("/act", action)

    asyncio.run(race())


def test_collector_rejects_interrupted_capture(runtime):
    session, score = runtime
    session.controller.execute_action = AsyncMock(side_effect=RuntimeError("interrupted"))
    with pytest.raises(RuntimeError, match="interrupted"):
        asyncio.run(session.call("/act", {"action_type": "RELOAD"}))
    with pytest.raises(RuntimeError, match="Incomplete"):
        asyncio.run(session.call("/seal", None))
    with pytest.raises(ValueError):
        score.verified_capture(session.directory)


def test_zero_action_capture_and_error_policy(runtime):
    session, score = runtime
    with pytest.raises(ValueError):
        score.verified_capture(session.directory)
    asyncio.run(session.call("/seal", None))
    summary = score.verified_capture(session.directory)
    assert not list(session.directory.glob("final_*"))
    evaluate = score.Evaluator.return_value.evaluate
    evaluate.return_value = {"error": "No HTML file found", "overall_success": False, "success_rate": 0.0}
    for record in (summary, {"steps": 1, "reason": "fail"}):
        assert score.evaluate_result(session.directory, record)["success_rate"] == 0
    with pytest.raises(RuntimeError, match="No HTML"):
        score.evaluate_result(session.directory, {"steps": 1, "reason": "active"})
    evaluate.return_value = {"error": "Unexpected evaluator failure"}
    with pytest.raises(RuntimeError, match="Unexpected evaluator failure"):
        score.evaluate_result(session.directory, summary)


@pytest.mark.parametrize("kind", ["", None, 4, [], {}])
def test_invalid_kinds_are_counted_failures(runtime, kind):
    session, score = runtime
    session.controller.execute_action = AsyncMock()

    async def run():
        with pytest.raises(ValueError):
            await session.call("/act", {})
        result = await session.call("/act", {"action_type": kind})
        assert result == {"success": False, "error": f"Unknown action type: {kind}"}
        await session.call("/seal", None)

    asyncio.run(run())
    session.controller.execute_action.assert_not_awaited()
    assert score.verified_capture(session.directory)["steps"] == 1
    step = json.loads((session.directory / "traj.jsonl").read_text().splitlines()[-1])
    assert step["action"]["action_type"] == kind
    assert step["result"]["success"] is False


def test_verifier_is_offline_from_startup():
    import tomllib

    verifier = tomllib.loads((TEMPLATE / "task.toml").read_text())["verifier"]
    assert verifier["environment_mode"] == "separate"
    assert verifier["environment"]["network_mode"] == "no-network"
    assert verifier["network_mode"] == verifier["environment"]["network_mode"]


def test_browser_action_deadline_covers_upstream_retries():
    browser = load_file(TEMPLATE / "environment/browser_cli.py")
    reference = load_file(TEMPLATE / "solution/reference.py")
    # Four Playwright attempts, three backoffs and a final observation.
    for client in (browser, reference):
        with patch.object(client, "urlopen") as send:
            send.return_value.__enter__.return_value.read.return_value = b'{"success": false}'
            response = client.request("/act", {"action_type": "CLICK", "parameters": {}})
            assert response["success"] is False
            assert send.call_args.kwargs["timeout"] > 4 * 30 + 3 * 3 + 1
            send.assert_called_once()


@pytest.mark.parametrize("kind", ["DONE", "FAIL"])
def test_terminal_actions_stop_before_controller_validation(runtime, kind):
    session, score = runtime
    session.controller.execute_action = AsyncMock()
    action = {"action_type": kind, "parameters": {"answer": "end", "unexpected": 1}}

    async def run():
        result = await session.call("/act", action)
        assert result == {"success": True, "message": kind}
        with pytest.raises(ValueError, match="Session is complete"):
            await session.call("/act", {"action_type": "RELOAD"})
        with pytest.raises(ValueError, match="No active"):
            await session.call("/snapshot/refresh", None)
        await session.call("/seal", None)

    asyncio.run(run())
    session.controller.execute_action.assert_not_awaited()
    summary = score.verified_capture(session.directory)
    assert summary["reason"] == kind.lower()
    assert summary["success"] == (kind == "DONE")
    assert summary["steps"] == 1
    assert bool(list(session.directory.glob("final_*_raw.html"))) == (kind == "DONE")
    assert not list(session.directory.glob("step_*"))


def test_snapshot_precedes_transport_and_retries_do_not_touch_evidence(runtime):
    session, score = runtime
    session.controller.execute_action = AsyncMock(return_value={"success": True})

    def frame(n):
        return {
            **session.observation.return_value,
            "page_info": {"url": f"{session.frontend}/page{n}"},
            "raw_dom": f"<html>evidence {n}</html>",
            "dom": f"DOM {n}",
            "timestamp": float(n),
        }

    async def run():
        assert session.observation.await_count == 2
        assert (await session.call("/snapshot", None))["steps"] == 0
        assert session.observation.await_count == 2
        session.observation.side_effect = [frame(2), frame(3), frame(4)]
        await session.call("/act", {"action_type": "RELOAD"})
        assert session.observation.await_count == 4
        step = next(session.directory.glob("step_1_*_raw.html"))
        assert step.read_text() == frame(2)["raw_dom"]
        cached = await session.call("/snapshot", None)
        assert cached == {
            "page_info": frame(3)["page_info"], "dom": "DOM 3",
            "screenshot": frame(3)["screenshot"], "timestamp": 3.0, "steps": 1,
        }
        assert await session.call("/snapshot", None) == cached
        assert session.observation.await_count == 4
        before = dict(session.hashes)
        retry = await session.call("/snapshot/refresh", None)
        assert retry["timestamp"] == 4.0 and retry["dom"] == "DOM 4"
        assert retry["steps"] == 1 and "raw_dom" not in retry
        assert session.observation.await_count == 5
        assert session.hashes == before
        await session.call("/seal", None)
        with pytest.raises(ValueError, match="No active"):
            await session.call("/snapshot", None)

    asyncio.run(run())
    assert score.verified_capture(session.directory)["steps"] == 1
