"""Offline controls for the custom agent, using a stub completion, not a model run."""

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from harbor.models.agent.context import AgentContext
from models import ModelConfig, create_provider
from prompts import initial_prompt

from railbound.adapter import upstream_modules
from railbound.agent import RailboundAgent
from railbound.receipt import load_config


async def check(task, tmp):
    config = Path(__file__).with_name("mini.json")
    cfg = ModelConfig.load(config)
    agent = RailboundAgent(logs_dir=tmp, model_name="openai/" + cfg.api_model)
    env = AsyncMock()
    with (
        patch.dict(os.environ, {"RAILBOUND_CONFIG": str(config)}),
        upstream_modules(task / "tests"),
    ):
        with patch("models.create_provider") as factory:
            for mode in ("missing", "mismatch", "anthropic", "openai_chatgpt"):
                os.environ["RAILBOUND_CONFIG"] = (
                    "" if mode == "missing" else str(config)
                )
                bad = SimpleNamespace(
                    provider=mode if mode != "mismatch" else cfg.provider,
                    api_model="wrong",
                    supports_images=True,
                )
                with patch.object(ModelConfig, "load", return_value=bad):
                    try:
                        await agent.run("", env, AgentContext())
                    except ValueError:
                        continue
                    raise AssertionError(mode)
            factory.assert_not_called()
            env.download_file.assert_not_called()
        assert load_config(agent.model_name).api_model == cfg.api_model

        level = json.loads((task / "tests/level.json").read_bytes())
        expected = initial_prompt(level, mode="image_rules")
        instruction = (task / "instruction.md").read_bytes().decode()
        dest = tmp / "delivered"

        def download(src, out):
            assert src == "/app/board.png"
            shutil.copyfile(task / "environment/board.png", out)

        def upload(src, out):
            assert out == "/app/answer.txt"
            shutil.copyfile(src, dest)

        env.download_file.side_effect = download
        env.upload_file.side_effect = upload
        grade = run_path(str(task / "tests/grade.py"))["grade"]
        for value, reward in [
            ((task / "solution/answer.json").read_bytes(), "1"),
            (b"{}", "0"),
        ]:
            provider = create_provider(cfg)

            def complete(messages, provider=provider, value=value):
                assert messages[0]["content"][0]["text"] == expected
                return SimpleNamespace(
                    request=provider.build_request(messages),
                    text=value.decode(),
                    elapsed_seconds=0,
                    finish_reason="stop",
                    raw={"model": cfg.api_model, "id": "offline-fixture"},
                    usage={
                        "prompt_tokens": 12,
                        "completion_tokens": 5,
                        "prompt_tokens_details": {"cached_tokens": 3},
                    },
                )

            provider.complete = complete
            ctx = AgentContext()
            with patch("models.create_provider", return_value=provider):
                await agent.run(instruction, env, ctx)
            assert (ctx.n_input_tokens, ctx.n_output_tokens, ctx.n_cache_tokens) == (
                12,
                5,
                3,
            )
            assert dest.read_bytes() == value
            grade(dest, tmp)
            assert (
                Path(sys.modules["validator"].__file__)
                .resolve()
                .is_relative_to((task / "tests").resolve())
            )
            assert (tmp / "reward.txt").read_text() == reward
        print(
            "Offline configuration, prompt, usage, answer and grading controls passed"
        )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run without -O")
    with TemporaryDirectory() as d:
        asyncio.run(check(Path(sys.argv[1]), Path(d)))
