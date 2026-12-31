"""agentif-direct sends exactly the requests upstream's prediction stage sends (mocked model API).

Upstream side: batch_eval.prediction_cmd(...) for an upstream model config, run as a subprocess
(the real 0.prediction_api.py CLI). Harbor side: AgentIFDirectAgent's request path. The mock
server records every request body; the two sets must be identical, and so must the replies
each side saves.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from harbor.agents.installed.base import AgentAuthenticationError, ApiUsageLimitError
from harbor.models.job.config import JobConfig
from harbor.models.trial.result import ExceptionInfo
from mock_openai import MockOpenAI

from agentif.direct_agent import AgentIFDirectAgent, fatal_error_type, load_prediction_module, prediction_args
from agentif.parity import SOLVER_CONFIG

ADAPTER_ROOT = Path(__file__).resolve().parents[1]

SAMPLE = [0, 5, 160, 225, 549, 700]
CONFIGS = [
    ("qwen3.8-flash", "thinking"),
    ("qwen3.8-flash", "non_thinking"),
    ("deepseek-v4-pro", "thinking"),
    ("MiniMax-M2.7", "thinking"),
    ("glm-5.3", "thinking"),
]


@pytest.fixture
def sample(records):
    multi_turn = next(i for i, r in enumerate(records) if [m["role"] for m in r["input"]].count("user") > 2)
    return [*SAMPLE, multi_turn]


def canonical(bodies):
    return sorted(json.dumps(b, ensure_ascii=False, sort_keys=True) for b in bodies)


@pytest.mark.parametrize("stem, mode", CONFIGS)
def test_requests_match_upstream_prediction_stage(
    upstream_checkout, records, sample, tmp_path, monkeypatch, stem, mode
):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "eval.json").write_text(json.dumps([records[i] for i in sample], ensure_ascii=False))

    with MockOpenAI("model") as model:
        monkeypatch.setenv("MODEL_BASE_URL", model.base_url)
        monkeypatch.setenv("MODEL_API_KEY", "mock-key")

        # Upstream: the exact command batch_eval builds for this config and mode.
        monkeypatch.syspath_prepend(str(upstream_checkout / "code4eval"))
        batch_eval = importlib.import_module("batch_eval")
        config = batch_eval.load_models([stem])[0]
        backend = batch_eval.APIBackend(config)
        g = {"eval_python": sys.executable, "input_dir": str(data_dir), "prediction": {"num_workers": 1}}
        paths = {"pred_dir": tmp_path / "pred", "pred_cache": tmp_path / "pred.pkl"}
        cmd = batch_eval.prediction_cmd(g, config, config["modes"][mode], backend, paths)
        subprocess.run(cmd, check=True, capture_output=True, text=True, cwd=upstream_checkout)
        upstream_bodies = list(model.requests)
        upstream_replies = sorted(
            r["output"]["content"] for r in json.loads((tmp_path / "pred" / "eval.json").read_text())
        )
        model.requests.clear()

        # Harbor: the agent's request path for the same config and mode.
        args = prediction_args(upstream_checkout / "configs" / f"{stem}.yaml", mode, tmp_path / "agent.pkl")
        prediction = load_prediction_module()
        harbor_replies = sorted(
            prediction.process_single_entry({"input": records[i]["input"]}, args)["output"]["content"]
            for i in sample
        )
        harbor_bodies = list(model.requests)

    assert len(upstream_bodies) == len(sample)
    assert canonical(harbor_bodies) == canonical(upstream_bodies)
    assert harbor_replies == upstream_replies


class StubEnvironment:
    """Just enough of BaseEnvironment for the agent's file transfer."""

    def __init__(self, messages_file: Path, workspace: Path):
        self.messages_file = messages_file
        self.workspace = workspace

    async def download_file(self, source_path, target_path):
        assert source_path == "/opt/agentif/messages.json"
        Path(target_path).write_bytes(self.messages_file.read_bytes())

    async def upload_file(self, source_path, target_path):
        assert target_path == "/workspace/response.txt"
        (self.workspace / "response.txt").write_bytes(Path(source_path).read_bytes())


def write_api_config(path: Path, base_url: str) -> Path:
    path.write_text(
        "backend: api\nmodel_name: mock-model\napi:\n"
        f"  base_url: {base_url}\n  api_key: mock\n  model: mock-model\n"
        "modes:\n  non_thinking:\n    temperature: 0.0\n    top_p: 0.95\n    max_tokens: 64\n"
    )
    return path


def test_agent_writes_the_reply_into_the_task(tasks_dir, tmp_path):
    task = tasks_dir / "agentif-160"
    with MockOpenAI("model") as model:
        config = write_api_config(tmp_path / "mock.yaml", model.base_url)
        agent = AgentIFDirectAgent(tmp_path / "logs", model_config=str(config), mode="non_thinking")
        env = StubEnvironment(task / "environment" / "messages.json", tmp_path)
        asyncio.run(agent.run("ignored", env, None))
        sent = model.requests[0]
    messages = json.loads((task / "environment" / "messages.json").read_text())
    assert sent["messages"] == messages and sent["model"] == "mock-model"
    assert (tmp_path / "response.txt").read_text().startswith("mock reply ")
    record = json.loads((tmp_path / "logs" / "prediction.json").read_text())
    assert "api_key" not in record["request"]


def run_agent_against(policy, task, tmp_path):
    with MockOpenAI(policy) as model:
        config = write_api_config(tmp_path / "mock.yaml", model.base_url)
        agent = AgentIFDirectAgent(tmp_path / "logs", model_config=str(config), mode="non_thinking")
        env = StubEnvironment(task / "environment" / "messages.json", tmp_path)
        try:
            asyncio.run(agent.run("ignored", env, None))
            return None, model.requests
        except Exception as exc:  # noqa: BLE001 - the test inspects the type
            return exc, model.requests


def test_http_500_after_retries_is_scored_as_empty_like_upstream(tasks_dir, tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    error, requests = run_agent_against("down", tasks_dir / "agentif-160", tmp_path)
    assert error is None
    # 3 upstream attempts, each with the OpenAI SDK's 2 retries on a 5xx.
    assert len(requests) == 9
    assert (tmp_path / "response.txt").read_text() == ""
    record = json.loads((tmp_path / "logs" / "prediction.json").read_text())
    assert "prediction_failed" in record and record["fatal"] is None


@pytest.mark.parametrize(
    "policy, expected",
    [
        ("status:401:Incorrect API key provided", AgentAuthenticationError),
        ("status:403:forbidden", AgentAuthenticationError),
        ("status:402:Insufficient Balance", ApiUsageLimitError),
        (
            "status:429:You exceeded your current quota, please check your plan and billing details",
            ApiUsageLimitError,
        ),
    ],
)
def test_fatal_model_errors_raise_a_non_gradable_harbor_error(
    tasks_dir, tmp_path, monkeypatch, policy, expected
):
    monkeypatch.setattr("time.sleep", lambda s: None)
    error, _ = run_agent_against(policy, tasks_dir / "agentif-160", tmp_path)
    assert type(error) is expected
    assert not (tmp_path / "response.txt").exists()  # nothing is uploaded for grading
    record = json.loads((tmp_path / "logs" / "prediction.json").read_text())
    assert record["fatal"] == expected.__name__
    # Harbor's own policy: neither can ever carry a valid reward.
    info = ExceptionInfo.from_exception(error)
    assert info.policy.has_valid_reward is False
    if expected is AgentAuthenticationError:
        assert info.policy.should_grade is False and info.policy.should_retry is False
    # With the reference configs, a usage-limit failure is not graded or retried either.
    for name in ("run_agentif_direct.yaml", "run_agentif_parity.yaml"):
        job = JobConfig.model_validate(yaml.safe_load((ADAPTER_ROOT / name).read_text()))
        policy_ = ExceptionInfo.from_exception(error, override_error_policy=job.override_error_policy).policy
        assert (policy_.should_grade, policy_.has_valid_reward) == (False, False)
        assert not job.retry.is_retryable(type(error).__name__)


def test_fatal_classification_matches_upstream_regex():
    prediction = load_prediction_module()
    assert fatal_error_type(prediction, "Error code: 500 - server error") is None
    assert fatal_error_type(prediction, "Connection error.") is None
    assert fatal_error_type(prediction, "Error code: 401 - invalid api key") is AgentAuthenticationError
    assert fatal_error_type(prediction, "Your account has insufficient balance") is ApiUsageLimitError
    assert fatal_error_type(prediction, "arrears on the account") is ApiUsageLimitError


# ----------------------------------------------------------------------------- the parity solver config


@pytest.fixture(scope="module")
def parity_runtime(upstream_checkout, tmp_path_factory):
    from agentif.parity import prepare_upstream

    runtime = tmp_path_factory.mktemp("runtime") / "AgentIF"
    prepare_upstream(upstream_checkout, runtime, "parity")
    return runtime


def test_flash_config_requests_match_upstream(parity_runtime, records, sample, tmp_path, monkeypatch):
    """The shared Flash config through upstream's batch_eval (from the prepared runtime) and
    through agentif-direct (the adapter's copy of the same file) sends the same bodies."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "eval.json").write_text(json.dumps([records[i] for i in sample], ensure_ascii=False))
    with MockOpenAI("model") as model:
        monkeypatch.setenv("MODEL_BASE_URL", model.base_url)
        monkeypatch.setenv("MODEL_API_KEY", "mock-key")
        monkeypatch.syspath_prepend(str(parity_runtime / "code4eval"))
        sys.modules.pop("batch_eval", None)
        batch_eval = importlib.import_module("batch_eval")
        try:
            (config,) = batch_eval.load_models(["deepseek-v4.1-flash"])
        finally:
            sys.modules.pop("batch_eval", None)
        assert list(config["modes"]) == ["thinking"]  # one mode: no doubled runs
        backend = batch_eval.APIBackend(config)
        g = {"eval_python": sys.executable, "input_dir": str(data_dir), "prediction": {"num_workers": 1}}
        paths = {"pred_dir": tmp_path / "pred", "pred_cache": tmp_path / "pred.pkl"}
        cmd = batch_eval.prediction_cmd(g, config, config["modes"]["thinking"], backend, paths)
        subprocess.run(cmd, check=True, capture_output=True, text=True, cwd=parity_runtime)
        upstream_bodies = list(model.requests)
        model.requests.clear()

        args = prediction_args(SOLVER_CONFIG, "thinking", tmp_path / "agent.pkl")
        prediction = load_prediction_module()
        for i in sample:
            prediction.process_single_entry({"input": records[i]["input"]}, args)
        harbor_bodies = list(model.requests)

    assert canonical(harbor_bodies) == canonical(upstream_bodies) and len(upstream_bodies) == len(sample)
    body = upstream_bodies[0]
    assert body["model"] == "deepseek-flash"
    assert (body["temperature"], body["top_p"], body["max_tokens"], body["reasoning_effort"]) == (
        1.0,
        0.95,
        32768,
        "max",
    )
    assert set(body) == {"messages", "model", "temperature", "top_p", "max_tokens", "reasoning_effort"}
