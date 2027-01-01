"""Regression checks for action input and capture integrity in a generated task."""
import asyncio
import base64
import importlib.util
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, patch

from PIL import Image


def must_reject(call):
    try:
        call()
    except (ValueError, FileNotFoundError):
        return
    raise AssertionError("Invalid input was accepted")


async def check(task):
    sys.path[:0] = [str(task/"environment/browser"), str(task/"tests")]
    from action_input import validate_action
    from score import evaluate_result, verified_capture
    from service import Session

    url = "http://localhost:3000"
    for amount in ("12", True, 2.5, None, {}):
        must_reject(lambda amount=amount: validate_action({"action_type":"SCROLL",
                      "parameters":{"direction":"down", "amount":amount}}, url))
    for x in ("12", True, float("inf"), float("nan"), {}):
        must_reject(lambda x=x: validate_action({"action_type":"CLICK","parameters":{"x":x,"y":10}}, url))
    for selector in ("unknown=button", "css=button >> unknown=label"):
        must_reject(lambda selector=selector: validate_action({"action_type":"CLICK","parameters":{"selector":selector}}, url))
    for selector in ("css=button", "text=Open", "button:has-text('Open') >> nth=-1", "input[name='tag']"):
        validate_action({"action_type":"CLICK","parameters":{"selector":selector}}, url)
    validate_action({"action_type":"SCROLL","parameters":{"direction":"down","amount":30}}, url)
    validate_action({"action_type":"CLICK","parameters":{"x":1.5,"y":2}}, url)
    png = io.BytesIO()
    Image.new("RGB", (2,2)).save(png,format="PNG")
    obs = {"raw_dom":"<html><body>fixture</body></html>", "page_info":{"url":url},
           "screenshot":base64.b64encode(png.getvalue()).decode()}
    await check_failed_steps(task, Session, verified_capture, obs)
    for actions in ([], ["FAIL"], ["RELOAD"], ["RELOAD","FAIL"], ["DONE"]):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            session = Session("fixture", folder, 3000, 5100)
            session.observation = AsyncMock(return_value=obs)
            session.controller.execute_action = AsyncMock(return_value={"success":True})
            await session.record(None, None)
            for kind in actions:
                await session.call("/act", {"action_type":kind,"parameters":{}})
            must_reject(lambda folder=folder: verified_capture(folder))
            await session.call("/seal", None)
            summary = verified_capture(folder)
            assert summary["steps"] == len(actions)
            assert bool(list(folder.glob("final_*_raw.html"))) == bool(actions and actions[-1] == "DONE")
            if not actions or actions == ["FAIL"]:
                measured = evaluate_result(folder, summary)
                assert not measured["overall_success"] and measured["success_rate"] == 0
            snapshot = next(folder.glob("initial_*_raw.html"))
            saved = snapshot.read_bytes()
            snapshot.write_bytes(saved[:-3])
            must_reject(lambda folder=folder: verified_capture(folder))
            snapshot.write_bytes(saved)
            traj = folder/"traj.jsonl"
            traj.unlink()
            must_reject(lambda folder=folder: verified_capture(folder))
    with tempfile.TemporaryDirectory() as temp:
        session = Session("fixture", Path(temp), 3000, 5100)
        session.observation = AsyncMock(return_value=obs)
        session.controller.execute_action = AsyncMock(return_value={"success":True})
        await session.record(None, None)
        session.observation.side_effect = RuntimeError("fixture capture interrupted")
        try:
            await session.call("/act", {"action_type":"RELOAD","parameters":{}})
        except RuntimeError:
            pass
        else:
            raise AssertionError("Interrupted capture unexpectedly succeeded")
        must_reject(lambda: verified_capture(Path(temp)))


async def check_failed_steps(task, Session, verified_capture, obs):
    """A rejected action must survive CLI transport and leave a recoverable trial."""
    invalid = {"action_type":"CLICK", "parameters":{"selector":"unknown=button"}}
    valid = {"action_type":"RELOAD", "parameters":{}}
    with tempfile.TemporaryDirectory() as temp:
        session = Session("fixture", Path(temp), 3000, 5100)
        session.observation = AsyncMock(return_value=obs)
        session.controller.execute_action = AsyncMock(return_value={"success":True})
        await session.record(None, None)
        loop = asyncio.get_running_loop()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                try:
                    result = asyncio.run_coroutine_threadsafe(session.call("/act", body), loop).result(5)
                    status = 200
                except ValueError as error:
                    status, result = 400, {"error":str(error)}
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps(result).encode())

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = dict(os.environ, STRESSWEB_BROWSER_URL=f"http://127.0.0.1:{server.server_port}")
        try:
            for action, code in ((invalid, 1), (valid, 0), ({}, 2)):
                result = await asyncio.to_thread(subprocess.run,
                    [sys.executable, str(task/"environment/browser_cli.py"), "act", json.dumps(action)],
                    env=env, capture_output=True, text=True, timeout=10)
                assert result.returncode == code, result.stderr
                assert "Traceback" not in result.stderr
                payload = json.loads(result.stderr if code == 2 else result.stdout)
                if code == 2:
                    assert payload["http_status"] == 400
                else:
                    assert payload["success"] is (code == 0)
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close()
            thread.join()
        assert session.steps == 2
        rows = [json.loads(line) for line in (Path(temp)/"traj.jsonl").read_text().splitlines()]
        assert rows[1]["result"]["success"] is False and rows[2]["result"]["success"] is True
        session.controller.execute_action.assert_awaited_once_with(valid)
        for action in ({"action_type":"TYPE", "parameters":{}},
                       {"action_type":"NAVIGATE", "parameters":{"url":"http://example.com"}}):
            result = await session.call("/act", action)
            assert result["success"] is False
        session.controller.execute_action.assert_awaited_once_with(valid)
        assert session.steps == 4
        # Upstream ends the trial even when the policy adds terminal metadata.
        done = await session.call("/act", {"action_type":"DONE", "parameters":{"extra":1}})
        assert done["success"] and session.finished
        await session.call("/seal", None)
        assert verified_capture(Path(temp))["reason"] == "done"
        # The original evaluator remains the source of both reward values.
        from evaluator import Evaluator
        expected = Evaluator(temp).evaluate()
        output = Path(temp)/"verification"
        await asyncio.to_thread(subprocess.run, [sys.executable, str(task/"tests/score.py"), temp, str(output)], check=True)
        measured = json.loads((output/"checkpoints.json").read_text())
        rewards = json.loads((output/"reward.json").read_text())
        assert measured == expected
        assert rewards == {"reward":int(expected["overall_success"]),
                           "checkpoint_pass_rate":expected["success_rate"]}
        assert (output/"reward.txt").read_text() == f"{rewards['reward']}\n"

    # Exercise the real Harbor agent loop without a Harbor install or model API.
    base = ModuleType("harbor.agents.base")
    base.BaseAgent = object
    pinned = ModuleType("pinned")
    pinned.load_upstream = lambda: None
    source = Path(__file__).with_name("parity")/"harbor_note.py"
    sys.path.insert(0, str(source.parent))
    spec = importlib.util.spec_from_file_location("stressweb_parity_regression", source)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"harbor.agents.base":base, "pinned":pinned}):
        spec.loader.exec_module(module)

    class Policy:
        def __init__(self, *args, **kwargs):
            self.current_step, self.max_steps = 0, kwargs["max_steps"]
            self.action_history, self.observation_history = [], []

        async def get_next_action(self, observation, query):
            if self.current_step == 1:
                assert self.action_history[-1]["result"]["success"] is False
            return [invalid, {"action_type":""}, {"action_type":None}, {"action_type":[]},
                    valid, {"action_type":"DONE", "parameters":{}}][self.current_step]

    with tempfile.TemporaryDirectory() as temp:
        session = Session("fixture", Path(temp)/"evidence", 3000, 5100)
        session.directory.mkdir()
        session.observation = AsyncMock(return_value=obs)
        session.controller.execute_action = AsyncMock(return_value={"success":True})
        await session.record(None, None)

        async def execute(command, **kwargs):
            result = await session.call("/act", json.loads(shlex.split(command)[2]))
            return SimpleNamespace(return_code=0 if result["success"] else 1,
                                   stdout=json.dumps(result), stderr="")

        agent = SimpleNamespace(policy_class=Policy, model_name="offline-fixture", logs_dir=Path(temp),
                                observe=AsyncMock(return_value=obs))
        await module.StressWebNoteAgent.run(agent, "fixture", SimpleNamespace(exec=execute), SimpleNamespace())
        await session.call("/seal", None)
        assert verified_capture(session.directory)["steps"] == 6
        session.controller.execute_action.assert_awaited_once_with(valid)
        assert verified_capture(session.directory)["reason"] == "done"


if __name__ == "__main__":
    asyncio.run(check(Path(sys.argv[1]).resolve()))
    print("Action validation and capture-integrity checks passed.")
