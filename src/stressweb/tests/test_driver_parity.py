"""Run both host drivers without Harbor, Chromium, Node or a model service."""

import asyncio
import io
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest


@pytest.fixture(params=["original", "harbor"])
def driver(request, tmp_path, monkeypatch):
    """Use real driver and API code with a one-step upstream policy stand-in."""
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts/parity"))
    monkeypatch.setitem(sys.modules, "harbor.agents.base", SimpleNamespace(BaseAgent=object))
    for name in ("harbor_note", "original", "pinned", "test_api"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    import harbor_note
    import original
    import test_api

    monkeypatch.setenv("STRESSWEB_MODEL", "fixture-model")
    monkeypatch.setenv("STRESSWEB_MODEL_API_KEY", "fixture-key")
    monkeypatch.setenv("STRESSWEB_MODEL_BASE_URL", "https://fixture.invalid/v1")
    monkeypatch.setenv("STRESSWEB_HTTP_TIMEOUT_SEC", "360")
    monkeypatch.setenv("STRESSWEB_TRIAL_TIMEOUT_SEC", "28800")
    monkeypatch.setenv("STRESSWEB_EXPECTED_MODEL", "fixture-model-2026")
    state = SimpleNamespace(
        side=request.param,
        logs=tmp_path / request.param,
        evaluate=Mock(return_value={}),
        send=Mock(),
        observations=[],
        actions=[],
    )
    monkeypatch.setattr(test_api, "urlopen", state.send)

    class Policy:
        def __init__(self, controller, model, max_steps, result_dir, **kwargs):
            self.current_step = 0
            self.max_steps = max_steps
            self.model = model
            self.action_history = []
            self.observation_history = []
            Path(result_dir).mkdir(exist_ok=True)

        async def get_next_action(self, observation, query):
            text = await test_api.call_openai([{"content": "private-prompt"}], self.model, 16384)
            return json.loads(text)

        async def run_task(self, query, url):
            # Match the upstream exception-to-result conversion.
            try:
                action = await self.get_next_action({}, query)
                if action["action_type"] == "PARSE_ERROR":
                    action = await self.get_next_action({}, query)
            except RuntimeError as exc:
                return {"reason": "agent_error", "steps": 0, "error": str(exc)}
            return {"reason": action["action_type"].lower(), "steps": 1}

    state.policy = Policy
    if request.param == "original":
        task = tmp_path / "task"
        site = task / "environment/browser/site"
        for section in ("frontend", "backend"):
            (site / section).mkdir(parents=True)
            (site / section / "package-lock.json").write_text("{}")
        (site.parent / "query.json").write_text('{"query": "fixture"}')
        monkeypatch.setattr(original, "load_upstream", lambda: Policy)
        manager = SimpleNamespace(start=AsyncMock(return_value=("url", 1, 2)), stop=AsyncMock())
        controller = SimpleNamespace(initialize=AsyncMock(), context=None, close=AsyncMock())
        for name, attrs in {
            "environment_manager": {"EnvironmentManager": Mock(return_value=manager)},
            "playwright_controller": {"PlaywrightController": Mock(return_value=controller)},
            "note_routes": {"install_routes": AsyncMock()},
            "score": {"evaluate_result": state.evaluate},
        }.items():
            monkeypatch.setitem(sys.modules, name, SimpleNamespace(**attrs))
        args = SimpleNamespace(task=task, output=tmp_path / "out", deps=site)
        state.logs = args.output / "original"
        state.run = lambda: original.run(args)
    else:

        async def execute(command, timeout_sec):
            if command.startswith("browser snapshot"):
                state.observations.append(command)
                return SimpleNamespace(return_code=0)
            state.actions.append(command)
            return SimpleNamespace(return_code=0, stdout='{"success": true}')

        async def download(remote, target):
            target.write_text('{"steps": 0, "screenshot": "frame", "dom": "html"}')

        environment = SimpleNamespace(exec=execute, download_file=download)
        agent = harbor_note.StressWebNoteAgent()
        agent.model_name = "fixture-model"
        agent.logs_dir = state.logs
        agent.policy_class = Policy
        state.run = lambda: agent.run("fixture", environment, SimpleNamespace())
    return state


def reply(kind="DONE", model="fixture-model-2026"):
    content = json.dumps({"action_type": kind, "parameters": {"extra": "private-action"}})
    return io.BytesIO(
        json.dumps(
            {
                "id": "completion-id",
                "model": model,
                "usage": {
                    "prompt_tokens": 3,
                    "completion_tokens": 2,
                    "total_tokens": 5,
                    "raw": "private",
                },
                "choices": [{"message": {"content": content}}],
            }
        ).encode()
    )


@pytest.mark.parametrize("kind", ["DONE", "FAIL"])
def test_terminal_and_model_provenance(driver, kind):
    driver.send.return_value = reply(kind)
    asyncio.run(driver.run())
    driver.send.assert_called_once()
    assert driver.send.call_args.kwargs["timeout"] == 360
    summary = json.loads((driver.logs / "trial.json").read_text())
    assert summary["steps"] == summary["calls"] == 1
    assert summary["trial_timeout_sec"] == 28800
    assert (summary["status"], summary["reason"]) == ("completed", kind.lower())
    call = json.loads((driver.logs / "model_calls.jsonl").read_text())
    assert call["requested_model"] == "fixture-model"
    assert call["returned_model"] == "fixture-model-2026"
    assert call["response_id"] == "completion-id"
    assert call["started_at"] <= call["ended_at"]
    assert call["step"] == call["call"] == 1
    assert call["usage"] == {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
    public = json.dumps([summary, call])
    for value in ("private", "fixture-key", "fixture.invalid"):
        assert value not in public
    if driver.side == "original":
        driver.evaluate.assert_called_once()
    else:
        assert len(driver.actions) == 1


@pytest.mark.parametrize("returned", [None, "different-snapshot"])
def test_snapshot_mismatch_invalidates_without_scoring(driver, returned):
    driver.send.return_value = reply(model=returned)
    with pytest.raises(RuntimeError):
        asyncio.run(driver.run())
    assert json.loads((driver.logs / "model_calls.jsonl").read_text())["status"] == "model_mismatch"
    assert json.loads((driver.logs / "trial.json").read_text())["status"] == "invalid"
    driver.evaluate.assert_not_called()
    assert not driver.actions


def test_policy_error_never_scores(driver, monkeypatch):
    monkeypatch.setattr(
        driver.policy, "get_next_action", AsyncMock(side_effect=RuntimeError("oops"))
    )
    with pytest.raises(RuntimeError):
        asyncio.run(driver.run())
    assert json.loads((driver.logs / "trial.json").read_text())["status"] == "invalid"
    driver.evaluate.assert_not_called()
    assert not driver.actions


def test_watchdog_stops_policy(driver, monkeypatch):
    async def pending(*args):
        await asyncio.Event().wait()

    monkeypatch.setenv("STRESSWEB_TRIAL_TIMEOUT_SEC", "0.02")
    monkeypatch.setattr(driver.policy, "get_next_action", pending)
    with pytest.raises(TimeoutError):
        asyncio.run(driver.run())
    assert json.loads((driver.logs / "trial.json").read_text())["status"] == "timeout"
    driver.evaluate.assert_not_called()
    assert not driver.actions


def test_retry_refreshes_atomic_frame(driver):
    driver.send.side_effect = [reply("PARSE_ERROR"), reply()]
    asyncio.run(driver.run())
    if driver.side == "harbor":
        assert driver.observations == [
            "browser snapshot > /tmp/note-observation.json",
            "browser snapshot --refresh > /tmp/note-observation.json",
        ]
    calls = [
        json.loads(row) for row in (driver.logs / "model_calls.jsonl").read_text().splitlines()
    ]
    assert [(call["call"], call["step"]) for call in calls] == [(1, 1), (2, 1)]


def test_network_timeout_sanitized_and_bounded_by_watchdog(driver, monkeypatch):
    monkeypatch.setenv("STRESSWEB_TRIAL_TIMEOUT_SEC", "10")
    driver.send.side_effect = TimeoutError("fixture-key")
    with pytest.raises(TimeoutError, match="Model request timed out"):
        asyncio.run(driver.run())
    call = json.loads((driver.logs / "model_calls.jsonl").read_text())
    assert call["status"] == "timeout"
    assert 0 < driver.send.call_args.kwargs["timeout"] == call["http_timeout_sec"] <= 10
    assert "fixture-key" not in json.dumps(call)
    driver.evaluate.assert_not_called()
    assert not driver.actions


def test_alias_without_pin_still_records_actual_snapshot(driver, monkeypatch):
    monkeypatch.delenv("STRESSWEB_EXPECTED_MODEL")
    monkeypatch.delenv("STRESSWEB_HTTP_TIMEOUT_SEC")
    monkeypatch.delenv("STRESSWEB_TRIAL_TIMEOUT_SEC")
    driver.send.return_value = reply()
    asyncio.run(driver.run())
    summary = json.loads((driver.logs / "trial.json").read_text())
    assert (summary["http_timeout_sec"], summary["trial_timeout_sec"]) == (120, 2400)
    assert summary["expected_model"] is None
    call = json.loads((driver.logs / "model_calls.jsonl").read_text())
    assert call["returned_model"] == "fixture-model-2026"


@pytest.mark.parametrize("failure", ["open", "close"])
def test_transient_log_failure_prevents_resampling(driver, monkeypatch, failure):
    driver.send.side_effect = [reply(), reply()]
    open_file = Path.open
    first_append = True

    @contextmanager
    def fail_on_close():
        yield io.StringIO()
        raise OSError("interrupted flush")

    def open_once(path, mode="r", *args, **kwargs):
        nonlocal first_append
        if path.name == "model_calls.jsonl" and mode == "a" and first_append:
            first_append = False
            if failure == "open":
                raise OSError("interrupted append")
            return fail_on_close()
        return open_file(path, mode, *args, **kwargs)

    get_action = driver.policy.get_next_action

    async def retry(*args):
        # Mirror the pinned policy's attempt to call the model again.
        try:
            return await get_action(*args)
        except (OSError, RuntimeError):
            return await get_action(*args)

    monkeypatch.setattr(Path, "open", open_once)
    monkeypatch.setattr(driver.policy, "get_next_action", retry)
    with pytest.raises(RuntimeError):
        asyncio.run(driver.run())
    assert not first_append
    driver.send.assert_called_once()
    driver.evaluate.assert_not_called()
    assert not driver.actions
    assert json.loads((driver.logs / "trial.json").read_text())["status"] == "invalid"
