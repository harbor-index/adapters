"""Offline protocol checks with synthetic inputs and mocked execution boundaries."""
import asyncio
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from agencybench import agent, isolated, verifier
from agencybench.adapter import AgencyBenchAdapter
from agencybench.registry import SCENARIO_BY_UPSTREAM_ID as SCENARIOS, select_scenarios, stage_prompt


@pytest.mark.parametrize("key,base", [
    ("SII_AGENT_API_KEY", "SII_AGENT_API_BASE_URL"),
    ("SII_OPENAI_API_KEY", "SII_OPENAI_BASE_URL"),
    ("OPENAI_API_KEY", "OPENAI_BASE_URL"),
])
def test_provider_aliases_and_options(key, base, monkeypatch):
    caller = object.__new__(agent.AgencyBenchAgent)
    caller._inner_agent = "sii"
    caller._extra_env = {key: "mock", base: "https://provider.invalid/v1",
                         "SII_USERNAME": "user", "SII_PASSWORD": "mock",
                         "SII_SYSTEM_PROMPT": "custom", "BRIDGE_TIMEOUT_MS": "210000",
                         "SII_MAX_TURNS": "25", "SII_TARGET_MODEL": "unused"}
    with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "unused"}, clear=True):
        env = caller._collect_forwarded_env()
    assert "ANTHROPIC_API_KEY" not in env
    transport = agent.HarborContainerTransport(
        environment=None, inner_agent="sii", model_name="requested", extra_env=env,
        runner_family="mcp_filesystem",
    )
    args = shlex.split(transport._build_inner_command())
    assert "provider.invalid" not in args[-2]
    sdk = SimpleNamespace(SiiAgentOptions=SimpleNamespace, SiiAgentSession=object)
    monkeypatch.setitem(sys.modules, "sii_agent_sdk", sdk)
    monkeypatch.setitem(sys.modules, "sii_agent_sdk.session_state", SimpleNamespace(ConversationTurn=object))
    from runpy import run_path
    with patch.dict(os.environ, transport._extra_env, clear=True):
        mod = run_path(str(Path(agent.__file__).with_name("sii_history.py")))
        opts = mod["build_options"]()
    assert opts.model == opts.env["SII_OPENAI_MODEL"] == "requested"
    assert opts.env["SII_OPENAI_API_KEY"] == opts.env["OPENAI_API_KEY"] == "mock"
    assert opts.env["SII_OPENAI_BASE_URL"] == opts.env["OPENAI_BASE_URL"] == "https://provider.invalid/v1"
    assert opts.env["SII_USERNAME"] == "user" and opts.env["SII_PASSWORD"] == "mock"
    assert (opts.timeout_ms, opts.system_prompt, opts.max_turns) == (210000, "custom", 25)
    assert opts.auth_type == "USE_OPENAI_WITH_SII_TOOLS"


@pytest.mark.parametrize("value", [0, -1])
def test_limit_is_positive(value):
    with pytest.raises(ValueError, match="positive"):
        select_scenarios(limit=value)


def test_research_prompt_scope():
    current = dict(query="Find a company", deliverables=["Findings", "Answer"], rubric="Current criteria")
    description = {"subtask1": current, "subtask2": {"rubric": "Later criteria"}}
    for scenario in ("Research/scenario2", "Research/scenario3"):
        spec = SCENARIOS[scenario]
        prompt = stage_prompt(spec, current)
        instruction = AgencyBenchAdapter._render_instruction_md(spec, description)
        assert prompt in instruction
        assert "- Findings\n- Answer" in prompt
        assert "Later criteria" not in instruction
        assert ("Current criteria" in prompt) == scenario.endswith("3")


@pytest.mark.parametrize("number", [2, 3])
def test_research_live_prompt_matches_stage_input(number, upstream_root, tmp_path, monkeypatch):
    from agencybench import controller
    spec = SCENARIOS[f"Research/scenario{number}"]
    monkeypatch.setattr(controller, "require_container", lambda: None)
    ctrl = controller.ScenarioController(spec=spec, upstream_scenario_dir=upstream_root/spec.upstream_rel_path,
                                         run_root=tmp_path, max_attempts=1)
    monkeypatch.setattr(ctrl.eval_mod.RubricEvaluator, "evaluate",
                        lambda *args: SimpleNamespace(score=10, notes=[]))
    prompts = {}
    def send(*, prompt, subtask, **kwargs):
        prompts[subtask] = prompt
        return ""
    ctrl.run(SimpleNamespace(send=send))
    assert len(prompts) == 5
    for subtask, prompt in prompts.items():
        current = ctrl.description[subtask]
        assert current["query"].strip() in prompt
        assert (current["rubric"] in prompt) == (number == 3)
        if number == 3:
            assert all(f"- {line}" in prompt for line in current["deliverables"])
            assert str(current["deliverables"]) not in prompt


@pytest.mark.parametrize("value", [b"partial menu", "partial menu"])
def test_timeout_retains_stdout(monkeypatch, tmp_path, value):
    monkeypatch.setattr(verifier, "require_container", lambda: None)
    # Model the private evalspace without touching any host directory.
    root = MagicMock()
    root.is_symlink.return_value = False
    root.is_dir.return_value = True
    root.parents = ()
    monkeypatch.setattr(verifier, "Path", lambda path: SimpleNamespace(resolve=lambda **kwargs: root))
    monkeypatch.setattr(os, "chown", lambda *args, **kwargs: None)
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("fixture", 1, output=value)
    monkeypatch.setattr(subprocess, "run", timeout)
    code, output, _ = verifier._restricted_command(["fixture"], cwd=tmp_path)
    assert (code, output) == (124, "partial menu")


@pytest.mark.parametrize("invalid", [False, True])
def test_verifier_exit_contract(tmp_path, monkeypatch, invalid):
    failure = verifier.VerifierSecurityError if invalid else RuntimeError
    def fail(**kwargs):
        raise failure("fixture")
    monkeypatch.setattr(verifier, "verify_scenario", fail)
    txt, data, report = (tmp_path/n for n in ("reward.txt", "reward.json", "report.json"))
    for p in (txt, data):
        p.write_text("stale")
    monkeypatch.setattr(sys, "argv", ["verify", "--runner-family", "research_rubric",
        "--description", "unused", "--eval-script", "unused", "--reward-txt", str(txt),
        "--reward-json", str(data), "--report-json", str(report)])
    if invalid:
        assert verifier.main() is None
        assert float(txt.read_text()) == 0 and json.loads(data.read_text()) == {"reward": 0}
    else:
        with pytest.raises(SystemExit) as exit_info:
            verifier.main()
        assert exit_info.value.code != 0
        assert not txt.exists() and not data.exists()


@pytest.mark.parametrize("invalid,expected", [(False, 0.6), (True, 0.4)])
def test_partial_replay_retains_prior_stages(tmp_path, monkeypatch, invalid, expected):
    monkeypatch.setattr(verifier, "require_container", lambda: None)
    class Rubric:
        def evaluate(self, name, workspace):
            score = 10 if (workspace / name).is_file() else 0
            return SimpleNamespace(score=score, notes=[])
    monkeypatch.setattr(verifier, "load_upstream_module",
                        lambda *a, **kw: SimpleNamespace(RubricEvaluator=Rubric))
    description = tmp_path/"description.json"
    description.write_text('{"subtask_count": 5}')
    workspace, stages = tmp_path/"workspace", tmp_path/"stages"
    workspace.mkdir()
    for i in (1, 2):
        name = f"subtask{i}"
        (stages/name).mkdir(parents=True)
        (stages/name/name).touch()
    (stages/"active_stage").write_text("subtask3")
    (workspace/"subtask3").touch()
    if invalid:
        (stages/"invalid_workspace").touch()
    result = verifier.verify_scenario(runner_family="research_rubric", upstream_eval_script=tmp_path/"eval.py",
                                      description_path=description, workspace=workspace, stages_dir=stages)
    assert result["reward"] == expected
    assert result["subtask_scores_raw"] == [10, 10, 0 if invalid else 10, 0, 0]


def test_missing_sii_runtime_credentials_stop_before_turn():
    env = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(return_code=1)))
    transport = agent.HarborContainerTransport(environment=env, inner_agent="sii",
                                              model_name="offline")
    with pytest.raises(agent.HealthcheckError):
        asyncio.run(transport.validate_provider())
    assert shlex.split(env.exec.await_args.args[0])[-1] == "--check"


def test_inner_timeout_preserves_workspace_for_harbor():
    env = SimpleNamespace(exec=AsyncMock(side_effect=[SimpleNamespace(return_code=0), TimeoutError()]),
                          upload_file=AsyncMock(), download_file=AsyncMock())
    transport = agent.HarborContainerTransport(environment=env, inner_agent="fixture", model_name=None)
    with pytest.raises(isolated.AgentOutputError, match="timed out"):
        asyncio.run(transport.exchange(subtask="subtask3", attempt=1, prompt="task",
                                       workspace_notice="", workspace=""))
    assert env.exec.await_count == 2
    env.download_file.assert_not_awaited()


def test_agent_exit_still_graded(tmp_path, monkeypatch):
    pytest.importorskip("harbor")
    from harbor.models.trial.error_policy import policy_for

    monkeypatch.setattr(agent, "_require_docker", lambda env: None)
    monkeypatch.setattr(agent, "run_isolated", AsyncMock(side_effect=isolated.AgentOutputError("stopped")))
    spec = SCENARIOS["Research/scenario3"]
    (tmp_path / spec.upstream_rel_path).mkdir(parents=True)
    obj = object.__new__(agent.AgencyBenchAgent)
    obj._upstream_root, obj._inner_agent = tmp_path, "fixture"
    obj._fixture_cmd, obj._max_attempts = None, 1
    obj.model_name = "fixture/nop"
    with pytest.raises(agent.NonZeroAgentExitCodeError) as failure:
        asyncio.run(obj.run(f"<!-- agencybench_task_id: {spec.task_id} -->", object(), None))
    policy = policy_for(type(failure.value).__name__)
    assert policy.should_grade and policy.has_valid_reward


def test_workspace_pack_failure_is_a_submission_error():
    env = SimpleNamespace(exec=AsyncMock(side_effect=[
        SimpleNamespace(return_code=0), SimpleNamespace(return_code=0, stdout=""),
        SimpleNamespace(return_code=1),
    ]), upload_file=AsyncMock(), download_file=AsyncMock())
    transport = agent.HarborContainerTransport(environment=env, inner_agent="fixture", model_name=None)
    with pytest.raises(isolated.InvalidWorkspace):
        asyncio.run(transport.exchange(subtask="subtask2", attempt=1, prompt="example",
                                       workspace_notice="", workspace=""))
    env.download_file.assert_not_awaited()


def test_missing_container_is_infrastructure(monkeypatch):
    monkeypatch.setattr(Path, "is_file", lambda self: False)
    with pytest.raises(RuntimeError, match="Docker") as exc:
        verifier.require_container()
    assert not isinstance(exc.value, verifier.VerifierSecurityError)
