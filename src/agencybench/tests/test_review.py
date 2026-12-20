"""Normal fixtures and mocked boundaries. No submission execution in this suite."""
import ast
import asyncio
from pathlib import Path
import shlex
import tomllib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from agencybench import agent, controller, isolated, verifier
from agencybench.adapter import AgencyBenchAdapter
from agencybench.registry import SCENARIO_BY_UPSTREAM_ID, select_scenarios

RESEARCH = SCENARIO_BY_UPSTREAM_ID["Research/scenario2"]


def test_host_does_not_grade():
    for module in (agent, isolated):
        tree = ast.parse(Path(module.__file__).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert node.module not in {"controller", "verifier", "stage_worker"}
            if isinstance(node, ast.Call):
                assert ast.unparse(node.func).split(".")[-1] not in {
                    "capture", "evaluate", "verify_scenario", "load_upstream_module",
                    "exec", "eval", "extractall", "download_dir",
                } or ast.unparse(node.func) in {"environment.exec", "self._env.exec"}


def test_worker_boundary(monkeypatch):
    launch = AsyncMock(side_effect=RuntimeError("mock stop"))
    monkeypatch.setattr(isolated, "build_worker", lambda *_: "trusted-image")
    monkeypatch.setattr(isolated.asyncio, "create_subprocess_exec", launch)
    with pytest.raises(RuntimeError, match="mock stop"):
        asyncio.run(isolated.run_isolated(RESEARCH, Path("."), None, 1))
    args = launch.await_args.args
    assert args[:2] == ("docker", "run")
    assert "--network=none" in args and not {"-v", "--mount", "--privileged"} & set(args)
    assert args[-3:] == ("agencybench.stage_worker", RESEARCH.task_id, "1")


def test_agent_entry(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "_require_docker", lambda env: None)
    relay = AsyncMock()
    monkeypatch.setattr(agent, "run_isolated", relay)
    caller = object.__new__(agent.AgencyBenchAgent)
    caller._inner_agent = "sii"
    (tmp_path / RESEARCH.upstream_rel_path).mkdir(parents=True)
    caller._upstream_root = tmp_path
    caller._max_attempts = 2
    caller._fixture_cmd = None
    caller.model_name = "requested"
    caller._extra_env = {"SII_TARGET_MODEL": "ambient"}
    text = f"<!-- agencybench_task_id: {RESEARCH.task_id} -->"
    environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=0)))
    asyncio.run(caller.run(text, environment, SimpleNamespace(metadata={})))
    assert shlex.split(environment.exec.await_args.args[0])[-1] == "--check"
    spec, _, transport, attempts = relay.await_args.args
    assert (spec, attempts) == (RESEARCH, 2)
    assert transport._extra_env["SII_TARGET_MODEL"] == "requested"
    assert transport._extra_env["SII_OPENAI_MODEL"] == "requested"


@pytest.mark.parametrize("kind", ["sii", "codex", "claude-code", "fixture"])
def test_launch_failure_stops(kind):
    env = SimpleNamespace(exec=AsyncMock(side_effect=[
        SimpleNamespace(return_code=0), SimpleNamespace(return_code=127)
    ]), upload_file=AsyncMock(), download_file=AsyncMock())
    bridge = agent.HarborContainerTransport(environment=env, model_name="requested",
                                             inner_agent=kind)
    with pytest.raises(isolated.AgentOutputError, match="127"):
        asyncio.run(bridge.exchange(subtask="subtask1", attempt=1, prompt="task",
                                    workspace_notice="notice", workspace=""))
    env.download_file.assert_not_awaited()
    assert env.exec.await_count == 2


@pytest.mark.parametrize("scenario", select_scenarios("implemented"), ids=lambda s: s.scenario_id)
def test_sii_trial_state_and_defaults(scenario):
    def make():
        return agent.HarborContainerTransport(
            environment=None, model_name="requested", inner_agent="sii",
            runner_family=scenario.runner_family,
        )
    transport = make()
    args = shlex.split(transport._build_inner_command())
    assert args[:3] == ["python3", "-I", "-c"]
    compile(args[3], "sii", "exec")
    assert args[-1] == shlex.split(transport._build_inner_command())[-1]
    assert args[-1] != shlex.split(make()._build_inner_command())[-1]
    tools = scenario.scenario_id in {"MCP/scenario2", "Code/scenario6", "Code/scenario7"}
    assert transport._extra_env["SII_AUTH_TYPE"] == ("USE_OPENAI_WITH_SII_TOOLS" if tools else "USE_OPENAI")


@pytest.mark.parametrize("scenario", ["Research/scenario2", "Research/scenario3",
                                       "Code/scenario6", "Code/scenario7"])
@pytest.mark.parametrize("values", [(8, 6), (6, 8), (8, 8)])
def test_stage_snapshot_matches_selected_attempt(upstream_root, monkeypatch, tmp_path, scenario, values):
    spec = SCENARIO_BY_UPSTREAM_ID[scenario]
    monkeypatch.setattr(controller, "require_container", lambda: None)
    ctrl = controller.ScenarioController(spec=spec, upstream_scenario_dir=upstream_root/spec.upstream_rel_path,
                                         run_root=tmp_path, max_attempts=2)
    ctrl.description["subtask_count"] = 1
    scores = iter(values)
    if spec.category == "Code":
        def measure(*args, **kwargs):
            return {"subtasks": [{"score": next(scores), "effective_loss": 1e-5}]}
        monkeypatch.setattr(verifier, "evaluate_code_loss_single", measure)
    else:
        def grade(*args):
            return SimpleNamespace(score=next(scores), notes=["more detail"])
        monkeypatch.setattr(ctrl.eval_mod.RubricEvaluator, "evaluate", grade)
    prompts = []

    def send(*, workspace, prompt, attempt, **kwargs):
        prompts.append(prompt)
        (workspace/"marker").write_text(str(attempt))
        return ""

    result = ctrl.run(SimpleNamespace(send=send))
    row = result.subtasks[0]
    winner = values.index(max(values)) + 1
    assert row.best_attempt == winner and row.best_score == max(values)
    assert (row.selected_workspace/"marker").read_text() == str(winner)
    assert (result.stages_dir/"subtask1/marker").read_text() == str(winner)
    if scenario == "Research/scenario2":
        assert "Previous feedback:" in prompts[1]


def test_generation(upstream_root, tmp_path):
    generated = AgencyBenchAdapter(tmp_path, upstream_dir=upstream_root, split="implemented").run()
    assert len(generated) == 9
    for folder in generated:
        config = tomllib.loads((folder/"task.toml").read_text())
        assert config["verifier"]["environment_mode"] == "separate"
        assert config["verifier"]["environment"]["network_mode"] == "no-network"
        assert config["artifacts"] == ["/workspace", "/tmp/.agencybench_stages"]
    java = (tmp_path/"agencybench-backend-scenario-02/instruction.md").read_text()
    assert "Java" in java and "C++17" not in java
    assert [s.scenario_id for s in select_scenarios("parity")] == [
        "Backend/scenario1", "Backend/scenario2", "Code/scenario1",
        "Code/scenario6", "MCP/scenario2", "Research/scenario2"]
    for n in [1, 6, 7]:
        assets = "source" if n == 1 else "workspace"
        folder = tmp_path/f"agencybench-code-scenario-{n:02}/tests/upstream"/assets
        for name in ("evaluate_equation.py", "equation.parquet"):
            assert (folder/name).read_bytes() == (upstream_root/f"AgencyBench-v2/Code/scenario{n}"/assets/name).read_bytes()


def test_parity_cannot_expand_or_mix_output(tmp_path):
    with pytest.raises(ValueError, match="outside"):
        select_scenarios("parity", ["Code/scenario4"])
    (tmp_path/"AgencyBench-v2").mkdir()
    (tmp_path/"other").mkdir()
    (tmp_path/"other/task.toml").write_text("")
    with pytest.raises(ValueError, match="unrelated"):
        AgencyBenchAdapter(tmp_path, upstream_dir=tmp_path, split="parity").run()


def test_wrong_environment_stops_before_exec():
    pytest.importorskip("harbor")
    env = SimpleNamespace(exec=AsyncMock())
    obj = object.__new__(agent.AgencyBenchAgent)
    with pytest.raises(RuntimeError, match="Docker"):
        asyncio.run(obj.setup(env))
    env.exec.assert_not_awaited()


def test_worker_failure_is_ungraded(monkeypatch, tmp_path):
    pytest.importorskip("harbor")
    from harbor.models.trial.error_policy import policy_for
    monkeypatch.setattr(agent, "_require_docker", lambda env: None)
    monkeypatch.setattr(agent, "run_isolated", AsyncMock(side_effect=RuntimeError("stopped")))
    obj = object.__new__(agent.AgencyBenchAgent)
    (tmp_path / RESEARCH.upstream_rel_path).mkdir(parents=True)
    obj._upstream_root = tmp_path
    obj._inner_agent = "fixture"
    obj._fixture_cmd = None
    obj._max_attempts = 1
    obj.model_name = "fixture/nop"
    text = f"<!-- agencybench_task_id: {RESEARCH.task_id} -->"
    with pytest.raises(agent.HealthcheckError) as failure:
        asyncio.run(obj.run(text, object(), None))
    policy = policy_for(type(failure.value).__name__)
    assert not policy.should_grade and not policy.has_valid_reward


def test_java_prompt_and_feedback(upstream_root, tmp_path, monkeypatch):
    spec = SCENARIO_BY_UPSTREAM_ID["Backend/scenario2"]
    monkeypatch.setattr(controller, "require_container", lambda: None)
    ctrl = controller.ScenarioController(spec=spec, upstream_scenario_dir=upstream_root/spec.upstream_rel_path,
                                        run_root=tmp_path, max_attempts=2)
    ctrl.description["subtask_count"] = 1
    prompts = []
    def send(**request):
        prompts.append(request["workspace_notice"] + request["prompt"])
        return ""
    rubric = SimpleNamespace(failed_points=["check output"], pass_count=8, total_points=10, score=8)
    monkeypatch.setattr(ctrl.eval_mod.CommandRunner, "capture", lambda *args: {})
    monkeypatch.setattr(ctrl.eval_mod.RubricEvaluator, "evaluate", lambda *args: rubric)
    ctrl.run(SimpleNamespace(send=send))
    assert "Java" in prompts[0] and "C++17" not in prompts[0]
    assert prompts[1].endswith("Focus on fixing these rubric gaps:\n- check output")


def test_opaque_workspace_round_trip(tmp_path):
    from agencybench.stage_worker import pack, unpack
    source = tmp_path/"source"
    destination = tmp_path/"destination"
    source.mkdir()
    destination.mkdir()
    (source/"notes.txt").write_text("normal fixture")
    (destination/"old.txt").write_text("prior turn")
    unpack(pack(source), destination)
    assert (destination/"notes.txt").read_text() == "normal fixture"
    assert not (destination/"old.txt").exists()


def test_fixture_never_forwards_credentials(monkeypatch):
    monkeypatch.setenv("SII_AGENT_API_KEY", "dummy")
    obj = object.__new__(agent.AgencyBenchAgent)
    obj._inner_agent = "fixture"
    obj._extra_env = {"OPENAI_API_KEY": "dummy"}
    assert obj._collect_forwarded_env() == {}
