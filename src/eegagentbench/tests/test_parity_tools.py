"""Tests for the parity agent, the parity scoring rule and the T6 reward.

    uv run --with pytest --with mcp==2.3.0 --with mcp-types==2.3.0 pytest tests

They need the upstream checkout that the adapter clones into
~/.cache/harbor-eegagentbench (or EEGAGENTBENCH_SOURCE). No model, Docker or
network is used: the MCP session and the model are replaced by scripted fakes.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest
from mcp_types import CallToolResult, TextContent

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "src"))

import metric  # noqa: E402
import run_eeg_native_agent as native  # noqa: E402
from eeg_agent_bench.types import ActionType, AgentAction, AgentResponse, ToolCallRequest  # noqa: E402
from eegagentbench.adapter import (  # noqa: E402
    TASKS, EegAgentBenchAdapter, fetch_upstream, hide_source, oracle_answer, parity_ids, read_jsonl,
)


@pytest.fixture(scope="session")
def source() -> Path:
    if os.environ.get("EEGAGENTBENCH_SOURCE"):
        return Path(os.environ["EEGAGENTBENCH_SOURCE"])
    return fetch_upstream(metric.DEFAULT_CACHE_DIR)


@pytest.fixture(scope="session")
def golds(source) -> dict[str, dict[str, dict]]:
    out = {}
    for task in TASKS:
        keys = read_jsonl(source / "benchmark" / "answer_keys" / f"{task}.jsonl")
        out[task] = {sid: json.loads(line)["gold"] for sid, line in keys.items()}
    return out


# ── parity agent and the MCP error flag ─────────────────────────────────

class ScriptedAgent:
    """Calls one tool, then answers. Records what it was shown."""

    tool_protocol = "text"

    def __init__(self, tool: str):
        self.tool = tool
        self.seen: list[list[dict]] = []

    def generate(self, messages, tools=None, response_schema=None) -> AgentResponse:
        self.seen.append([dict(m) for m in messages])
        if len(self.seen) == 1:
            call = ToolCallRequest(tool_call_id="call-1", name=self.tool, arguments={"record_id": "EPOCH_00001"})
            return AgentResponse(action=AgentAction(action_type=ActionType.TOOL_CALL, tool_calls=[call]))
        return AgentResponse(action=AgentAction(action_type=ActionType.FINAL_ANSWER,
                                                final_answer={"classification": "clean"}))


class FakeSession:
    """Stands in for mcp.ClientSession. `replies` maps a tool name to its result."""

    replies: dict[str, CallToolResult] = {}
    calls: list[str] = []

    def __init__(self, read, write):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def initialize(self):
        return None

    async def call_tool(self, name, arguments):
        FakeSession.calls.append(name)
        return FakeSession.replies[name]


def reply(text: str, is_error: bool = False) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=is_error)


@contextlib.asynccontextmanager
async def fake_client(url):
    yield None, None


@contextlib.asynccontextmanager
async def broken_client(url):
    raise ConnectionError("eeg-tools is down")
    yield None, None  # pragma: no cover


def run_native(tmp_path, source, monkeypatch, tool, replies, client=fake_client):
    line = read_jsonl(source / "benchmark" / "scenarios" / "T2.jsonl")["c2_artifact:edn_clean_0000"]
    scenario = tmp_path / "scenario.jsonl"
    scenario.write_text(hide_source("T2", line) + "\n", encoding="utf-8")
    agent = ScriptedAgent(tool)
    FakeSession.replies, FakeSession.calls = replies, []
    monkeypatch.setattr(native.AgentAdapterFactory, "create", staticmethod(lambda config: agent))
    monkeypatch.setattr(native, "ClientSession", FakeSession)
    monkeypatch.setattr(native, "streamable_http_client", client)
    monkeypatch.setattr(sys, "argv", ["run_eeg_native_agent.py",
                                      "--agent-config", str(HERE / "parity_agent.yaml"),
                                      "--mcp-url", "http://eeg-tools:8000/mcp",
                                      "--scenario", str(scenario),
                                      "--tools-config", str(source / "configs" / "tools.yaml"),
                                      "--out-dir", str(tmp_path / "agent")])
    code = native.main()
    run = json.loads((tmp_path / "agent" / "eeg-native-run.json").read_text(encoding="utf-8"))
    return code, run, agent


def test_service_error_makes_the_run_invalid(tmp_path, source, monkeypatch):
    code, run, agent = run_native(tmp_path, source, monkeypatch, "get_recording_info",
                                  {"get_recording_info": reply("service unavailable", is_error=True)})
    assert code == 1
    assert run["invalid"] is True and run["status"] == "failed"
    assert "service unavailable" in run["error"]
    assert run["prediction"] == {}
    assert len(agent.seen) == 1  # the error text never reached the model
    assert "submit_final_answer" not in FakeSession.calls


def test_broken_connection_makes_the_run_invalid(tmp_path, source, monkeypatch):
    code, run, agent = run_native(tmp_path, source, monkeypatch, "get_recording_info", {}, client=broken_client)
    assert code == 1
    assert run["invalid"] is True and "eeg-tools is down" in run["error"]


def test_ordinary_tool_error_goes_back_to_the_model(tmp_path, source, monkeypatch):
    unknown = "Tool 'compute_everything' is not allowed for this scenario."
    code, run, agent = run_native(tmp_path, source, monkeypatch, "compute_everything", {
        "compute_everything": reply(unknown),
        "submit_final_answer": reply("Final answer recorded. The task is over."),
    })
    assert code == 0
    assert run["invalid"] is False and run["status"] == "completed"
    assert run["prediction"] == {"classification": "clean"}
    assert unknown in json.dumps(agent.seen[1])  # the model saw the tool error and could recover
    assert FakeSession.calls == ["compute_everything", "submit_final_answer"]


def test_service_error_on_submission_makes_the_run_invalid(tmp_path, source, monkeypatch):
    code, run, agent = run_native(tmp_path, source, monkeypatch, "get_recording_info", {
        "get_recording_info": reply("{'record_id': 'EPOCH_00001'}"),
        "submit_final_answer": reply("internal error", is_error=True),
    })
    assert code == 1
    assert run["invalid"] is True and "internal error" in run["error"]


# ── parity rule in metric.py ────────────────────────────────────────────

def split_ids(golds) -> dict[str, str]:
    return {sid: task for task in TASKS for sid in parity_ids(task, golds[task])}


def gold_attempts(golds, ids) -> list:
    return [(sid, {"prediction": oracle_answer(task, golds[task][sid])}) for sid, task in ids.items()]


def test_parity_split_is_at_most_ten_percent(golds):
    ids = split_ids(golds)
    counts = {task: sum(t == task for t in ids.values()) for task in TASKS}
    assert counts == {"T1": 12, "T2": 18, "T4": 15, "T5": 20, "T6": 20}
    assert len(ids) <= 0.10 * 884


def test_parity_drops_a_task_that_stays_invalid(source, golds, capsys, tmp_path):
    ids = split_ids(golds)
    scenarios = {task: metric.load_task(source, task) for task in TASKS}
    bad = next(sid for sid, task in ids.items() if task == "T6")
    harbor = gold_attempts(golds, {s: t for s, t in ids.items() if s != bad}) + [(bad, None)] * 3
    out = tmp_path / "parity.json"
    metric.parity({"original": [gold_attempts(golds, ids)], "harbor": [harbor]}, set(ids), scenarios, out)
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["dropped"] == [bad] and report["scored"] == len(ids) - 1
    assert report["runs"]["harbor"][0] == {"attempted": len(ids), "valid": len(ids) - 1, "reruns": 2,
                                           "dropped_here": 1, "attempts_over_cap_ignored": 0}
    assert report["runs"]["original"][0]["valid"] == len(ids)
    for task in ("T1", "T2", "T4", "T5"):
        assert report["scores"][task]["original"]["mean"] == pytest.approx(1.0)
        assert report["scores"][task]["harbor"]["mean"] == pytest.approx(1.0)
    # both sides are scored without the dropped night, so they agree
    assert report["scores"]["T6"]["original"]["mean"] == pytest.approx(report["scores"]["T6"]["harbor"]["mean"])
    assert report["scores"]["T6"]["ranges_overlap"]


def test_parity_asks_for_a_rerun_while_attempts_are_left(source, golds, capsys):
    ids = split_ids(golds)
    scenarios = {task: metric.load_task(source, task) for task in TASKS}
    bad = next(iter(ids))
    harbor = gold_attempts(golds, {s: t for s, t in ids.items() if s != bad}) + [(bad, None)] * 2
    with pytest.raises(SystemExit) as stop:
        metric.parity({"original": [gold_attempts(golds, ids)], "harbor": [harbor]}, set(ids), scenarios, None)
    assert stop.value.code == 1
    assert f"({bad}) (invalid, attempt 2 of 3)" in capsys.readouterr().out


def test_attempts_beyond_the_cap_are_ignored():
    tasks = metric.tally([("a", None)] * 4)
    assert tasks["a"]["attempts"] == 3 and tasks["a"]["ignored"] == 1 and tasks["a"]["result"] is None


# ── T6 reward in tests/evaluate.py ──────────────────────────────────────

@pytest.fixture()
def evaluate(tmp_path, monkeypatch):
    path = HERE / "src" / "eegagentbench" / "task-template" / "tests" / "evaluate.py"
    spec = importlib.util.spec_from_file_location("eeg_evaluate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "TESTS", tmp_path / "tests")
    monkeypatch.setattr(module, "OUT", tmp_path / "out")
    monkeypatch.setattr(module, "ANSWER", tmp_path / "final_answer.json")
    return module


def grade(evaluate, source, golds, sid, answer):
    task = metric.task_of(sid)
    (evaluate.TESTS).mkdir(parents=True, exist_ok=True)
    for part, name in (("scenarios", "scenario.jsonl"), ("answer_keys", "answer_key.jsonl")):
        line = read_jsonl(source / "benchmark" / part / f"{task}.jsonl")[sid]
        (evaluate.TESTS / name).write_text(line + "\n", encoding="utf-8")
    evaluate.ANSWER.write_text(json.dumps({"scenario_id": sid, **answer}), encoding="utf-8")
    evaluate.main()
    return json.loads((evaluate.OUT / "result.json").read_text(encoding="utf-8"))


def test_t6_reward_is_the_upstream_five_stage_macro_f1(evaluate, source, golds):
    night = next(sid for sid, g in golds["T6"].items() if "N3" not in g["epoch_labels_aasm"])
    result = grade(evaluate, source, golds, night,
                   {"finished": True, "prediction": oracle_answer("T6", golds["T6"][night])})
    assert result["reward"] == pytest.approx(0.8)
    assert result["details"]["macro_f1_present_stages"] == pytest.approx(1.0)


def test_t6_unreadable_answer_is_scored_like_upstream(evaluate, source, golds):
    night = sorted(golds["T6"])[0]
    result = grade(evaluate, source, golds, night, {"finished": True, "prediction": {"hypnogram_rle": []}})
    assert result["details"]["n_valid_segments"] == 0
    assert 0 < result["reward"] < 0.2  # filled with Wake, as upstream does


def test_no_submission_scores_zero(evaluate, source, golds):
    night = sorted(golds["T6"])[0]
    result = grade(evaluate, source, golds, night, {"finished": False, "prediction": {}})
    assert result["reward"] == 0.0


def test_a_dropped_task_is_not_asked_for_again(source, golds, tmp_path):
    ids = split_ids(golds)
    scenarios = {task: metric.load_task(source, task) for task in TASKS}
    bad = next(sid for sid, task in ids.items() if task == "T5")
    rest = {s: t for s, t in ids.items() if s != bad}
    out = tmp_path / "parity.json"
    # dropped on the Harbor side, invalid once and never rerun on the original side
    metric.parity({"original": [gold_attempts(golds, rest) + [(bad, None)]],
                   "harbor": [gold_attempts(golds, rest) + [(bad, None)] * 3]}, set(ids), scenarios, out)
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["dropped"] == [bad] and "still_to_run" not in report


def test_a_type_left_without_a_class_is_reported(source, golds, tmp_path):
    ids = split_ids(golds)
    scenarios = {task: metric.load_task(source, task) for task in TASKS}
    clean = [sid for sid, task in ids.items() if task == "T2" and golds["T2"][sid]["label"] == "clean"]
    rest = {s: t for s, t in ids.items() if s not in clean}
    out = tmp_path / "parity.json"
    metric.parity({"original": [gold_attempts(golds, ids)],
                   "harbor": [gold_attempts(golds, rest) + [(sid, None) for sid in clean for _ in range(3)]]},
                  set(ids), scenarios, out)
    report = json.loads(out.read_text(encoding="utf-8"))
    assert "T2" in report["not_scored"] and "T2" not in report["scores"]


def test_one_side_gives_no_overlap_verdict(source, golds, tmp_path):
    ids = split_ids(golds)
    scenarios = {task: metric.load_task(source, task) for task in TASKS}
    out = tmp_path / "parity.json"
    metric.parity({"original": [gold_attempts(golds, ids)]}, set(ids), scenarios, out)
    report = json.loads(out.read_text(encoding="utf-8"))
    assert all(report["scores"][task]["ranges_overlap"] is None for task in report["scores"])


# ── files in the Docker build contexts ──────────────────────────────────

def test_files_that_differ_between_tasks_differ_in_name(source, tmp_path):
    """Docker may reuse a context file from another task's build if name, size and mtime agree."""
    tasks = EegAgentBenchAdapter(tmp_path, source, split="parity").run()
    for context in ("environment", "environment/eeg-tools", "tests"):
        seen = {}
        for task in tasks:
            for path in (task / context).iterdir():
                if path.is_file():
                    assert seen.setdefault(path.name, path.read_bytes()) == path.read_bytes(), f"{context}/{path.name}"
