import json
import shlex
from pathlib import Path
from types import SimpleNamespace

import anyio
import pytest
from clinic_server import LocalEnvironment, RunningClinic
from runtime_env import import_runtime, write_case
from test_doctor_agent import ScriptedDoctor
from upstream import ScriptedWorld

from agentclinic.adapter import AgentClinicAdapter
from agentclinic.agents.errors import RuntimeRequestError
from agentclinic.agents.gateway import ClinicGateway
from agentclinic.cases import load_cases

FIXTURE = Path(__file__).parent / "fixtures" / "medqa_ext_sample.jsonl"


@pytest.fixture
def clinic(tmp_path, monkeypatch):
    server = import_runtime(tmp_path / "runtime")
    monkeypatch.setenv("AGENTCLINIC_CASE_PATH", str(write_case(tmp_path / "case.json", load_cases(FIXTURE)[0])))
    state_path = tmp_path / "logs" / "consultation_state.json"
    monkeypatch.setenv("AGENTCLINIC_STATE_PATH", str(state_path))
    world = ScriptedWorld()
    mcp, _ = server.build_from_env(llm=lambda model, system, user: world.reply(system, user))
    with RunningClinic(mcp) as running:
        yield running, state_path, world


def test_gateway_round_trip_through_container_python(clinic):
    running, state_path, _ = clinic
    env = LocalEnvironment()
    gateway = ClinicGateway(env, base_url=running.url, python="python3")
    assert anyio.run(gateway.post, "ask_patient", 'What brings you in? It\'s "bad".') == ("ok", "Patient reply 1.")
    assert anyio.run(gateway.post, "submit_diagnosis", "Myasthenia gravis") == (
        "submitted",
        "Diagnosis recorded. The consultation is over.",
    )
    assert anyio.run(gateway.post, "ask_patient", "Still there?")[0] == "ended"
    assert json.loads(state_path.read_text())["transcript"][0]["text"] == 'What brings you in? It\'s "bad".'
    assert all("python3" in c for c in env.commands)


def test_gateway_raises_on_infrastructure_errors(tmp_path, monkeypatch):
    server = import_runtime(tmp_path / "runtime")
    monkeypatch.setenv("AGENTCLINIC_CASE_PATH", str(write_case(tmp_path / "case.json", load_cases(FIXTURE)[0])))
    monkeypatch.setenv("AGENTCLINIC_STATE_PATH", str(tmp_path / "logs" / "s.json"))

    def broken(model, system, user):
        raise RuntimeError("down")

    mcp, _ = server.build_from_env(llm=broken)
    with RunningClinic(mcp) as running:
        gateway = ClinicGateway(LocalEnvironment(), base_url=running.url, python="python3")
        with pytest.raises(RuntimeRequestError, match="502"):
            anyio.run(gateway.post, "ask_patient", "Hi")


def test_gateway_raises_when_clinic_unreachable():
    gateway = ClinicGateway(LocalEnvironment(), base_url="http://127.0.0.1:9", python="python3", wait_sec=1)
    with pytest.raises(RuntimeRequestError):
        anyio.run(gateway.post, "ask_patient", "Hi")


def test_wrong_diagnosis_control_agent(clinic, tmp_path):
    from agentclinic.agents.controls import WRONG_DIAGNOSIS, WrongDiagnosisAgent

    running, state_path, world = clinic
    agent = WrongDiagnosisAgent(logs_dir=tmp_path / "agent-logs", clinic_url=running.url, python="python3")
    assert WrongDiagnosisAgent.name() == "agentclinic-wrong-diagnosis" and agent.version() == "1.0.0"
    anyio.run(agent.run, "instruction", LocalEnvironment(), None)
    state = json.loads(state_path.read_text())
    assert state["diagnosis"] == f"DIAGNOSIS READY: {WRONG_DIAGNOSIS}"
    assert state["turns"] == 1 and world.calls == []


def test_in_flight_exit_control_leaves_a_call_running_and_scores_zero(tmp_path, monkeypatch):
    import threading
    import time

    from agentclinic.agents.controls import InFlightExitAgent

    server = import_runtime(tmp_path / "runtime")
    monkeypatch.setenv("AGENTCLINIC_CASE_PATH", str(write_case(tmp_path / "case.json", load_cases(FIXTURE)[0])))
    state_path = tmp_path / "logs" / "consultation_state.json"
    monkeypatch.setenv("AGENTCLINIC_STATE_PATH", str(state_path))
    entered = threading.Event()
    release = threading.Event()

    def slow(model, system, user):
        entered.set()
        release.wait(10)
        return "I fainted after using the bathroom."

    mcp, clinic = server.build_from_env(llm=slow)
    with RunningClinic(mcp) as running:
        agent = InFlightExitAgent(logs_dir=tmp_path / "agent-logs", clinic_url=running.url, python="python3")
        assert InFlightExitAgent.name() == "agentclinic-in-flight-exit" and agent.version() == "1.0.0"
        anyio.run(agent.run, "instruction", LocalEnvironment(), None)
        assert entered.wait(5)
        assert clinic.snapshot()["pending"] is not None and clinic.snapshot()["turns"] == 0
        sealed = {}
        sealer = threading.Thread(target=lambda: sealed.update(clinic.seal(wait=10)))
        sealer.start()
        time.sleep(0.2)
        release.set()
        sealer.join(10)
    assert sealed["sealed"] is True and sealed["turns"] == 1 and sealed["pending"] is None
    assert sealed["diagnosis"] is None


def test_scripted_control_sends_each_message_and_records_statuses(clinic, tmp_path):
    from agentclinic.agents.controls import ScriptedMessagesAgent

    running, state_path, _ = clinic
    agent = ScriptedMessagesAgent(
        logs_dir=tmp_path / "agent-logs",
        clinic_url=running.url,
        python="python3",
        messages='["Hello, what brings you in?"]',
        flood_chars=1001,
    )
    assert ScriptedMessagesAgent.name() == "agentclinic-scripted-messages" and agent.version() == "1.0.0"
    anyio.run(agent.run, "instruction", LocalEnvironment(), None)
    log = json.loads((tmp_path / "agent-logs" / "control.json").read_text())
    assert [entry["status"] for entry in log["sent"]] == ["rejected", "ok"]
    assert log["sent"][0]["bytes"] == 4004 and log["sent"][0]["characters"] == 1001
    assert json.loads(state_path.read_text())["turns"] == 1


@pytest.mark.parametrize(
    "path",
    [
        "agentclinic.agents.controls:WrongDiagnosisAgent",
        "agentclinic.agents.controls:InFlightExitAgent",
        "agentclinic.agents.controls:ScriptedMessagesAgent",
        "agentclinic.agents.doctor:AgentClinicDoctorAgent",
    ],
)
def test_agents_accept_tasks_with_mcp_servers(path):
    import importlib

    module, name = path.split(":")
    agent_class = getattr(importlib.import_module(module), name)
    assert agent_class.capabilities.mcp_servers is True
    assert agent_class.import_path() == path


def test_wrong_control_fails_unless_the_clinic_acknowledges_the_submission(tmp_path, monkeypatch):
    from agentclinic.agents import controls

    async def busy(self, action, text):
        return "busy", "Busy: your previous turn is still being answered."

    monkeypatch.setattr(controls.ClinicGateway, "post", busy)
    agent = controls.WrongDiagnosisAgent(logs_dir=tmp_path / "agent-logs")
    with pytest.raises(RuntimeRequestError, match="busy"):
        anyio.run(agent.run, "instruction", LocalEnvironment(), None)


@pytest.mark.parametrize("deadline", [None, "50", "900", "3000"])
def test_client_waits_longer_than_the_simulator_deadline(monkeypatch, deadline):
    if deadline is None:
        monkeypatch.delenv("AGENTCLINIC_LLM_DEADLINE", raising=False)
    else:
        monkeypatch.setenv("AGENTCLINIC_LLM_DEADLINE", deadline)
    gateway = ClinicGateway(None)
    assert gateway.call_timeout_sec >= max(float(deadline or 50) + 60, 300)
    assert gateway.exec_timeout_sec > gateway.wait_sec + gateway.call_timeout_sec
    assert gateway.command("ask_patient", "Hi").endswith(f" {gateway.wait_sec} {gateway.call_timeout_sec}")


def test_client_timeout_decides_whether_a_slow_reply_arrives(tmp_path, monkeypatch):
    import time

    server = import_runtime(tmp_path / "runtime")
    monkeypatch.setenv("AGENTCLINIC_CASE_PATH", str(write_case(tmp_path / "case.json", load_cases(FIXTURE)[0])))
    monkeypatch.setenv("AGENTCLINIC_STATE_PATH", str(tmp_path / "logs" / "s.json"))

    def slow(model, system, user):
        time.sleep(1.5)
        return "I fainted."

    mcp, _ = server.build_from_env(llm=slow)
    with RunningClinic(mcp) as running:
        patient = ClinicGateway(LocalEnvironment(), base_url=running.url, call_timeout_sec=20)
        assert anyio.run(patient.post, "ask_patient", "Hi") == ("ok", "I fainted.")
        hasty = ClinicGateway(LocalEnvironment(), base_url=running.url, call_timeout_sec=0.3)
        with pytest.raises(RuntimeRequestError, match="exited with 1"):
            anyio.run(hasty.post, "ask_patient", "Hi again")


class RecordingEnvironment:
    def __init__(self):
        self.calls = []

    async def exec(self, command, timeout_sec=None, **kwargs):
        self.calls.append((shlex.split(command), timeout_sec))
        outcome = {"status": 200, "body": {"status": "submitted", "reply": "Diagnosis recorded."}}
        return SimpleNamespace(stdout=json.dumps(outcome), stderr="", return_code=0)


@pytest.mark.parametrize("override, call_timeout", [({}, 960.0), ({"clinic_timeout_sec": "1200"}, 1200.0)])
def test_doctor_agent_run_waits_for_the_simulator(tmp_path, monkeypatch, override, call_timeout):
    from agentclinic.agents import doctor

    chat = ScriptedDoctor(["DIAGNOSIS READY: Myasthenia gravis"])
    chat.usage = {"prompt_tokens": 1, "completion_tokens": 1}
    chat.last_model = "gpt-4o-mini-2024-07-18"
    monkeypatch.setattr(doctor, "make_chat", lambda: chat)
    monkeypatch.setenv("AGENTCLINIC_LLM_DEADLINE", "900")
    task = AgentClinicAdapter(tmp_path / "out", source=FIXTURE, limit=1).run()[0]
    agent = doctor.AgentClinicDoctorAgent(logs_dir=tmp_path / "agent", model_name="gpt-4o-mini", **override)
    environment = RecordingEnvironment()
    anyio.run(agent.run, (task / "instruction.md").read_text(), environment, None)
    [(argv, exec_timeout)] = environment.calls
    wait, sent_timeout = float(argv[-2]), float(argv[-1])
    assert sent_timeout == call_timeout
    assert exec_timeout > wait + sent_timeout
