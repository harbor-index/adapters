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
from mock_openai import MockOpenAI

from agentif.direct_agent import AgentIFDirectAgent, load_prediction_module, prediction_args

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


def test_fatal_api_error_raises_instead_of_scoring(tasks_dir, tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    task = tasks_dir / "agentif-160"
    with MockOpenAI("down") as model:
        config = write_api_config(tmp_path / "mock.yaml", model.base_url)
        agent = AgentIFDirectAgent(tmp_path / "logs", model_config=str(config), mode="non_thinking")
        env = StubEnvironment(task / "environment" / "messages.json", tmp_path)
        # A 500 is not an auth/billing error: upstream scores the instruction as the empty reply.
        asyncio.run(agent.run("ignored", env, None))
    assert (tmp_path / "response.txt").read_text() == ""
    assert "prediction_failed" in json.loads((tmp_path / "logs" / "prediction.json").read_text())
