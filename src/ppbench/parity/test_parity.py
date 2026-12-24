"""Run from src/ppbench with uv run --frozen --with harbor==0.29.0 python parity/test_parity.py."""

import importlib.util
import inspect
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import ppbench
from openai import AsyncOpenAI
from ppbench import Puzzle, load_dataset
from ppbench.benchmarks import DirectAskStrategy

from ppbench_adapter.parity import (
    MODEL,
    SETTINGS,
    make_model,
    record_requests,
    summarize,
)
from ppbench_adapter.parity_agent import PromptStrategy, run_strategy


def patched_module(root, name):
    path = root / "ppbench/benchmarks" / (name + ".py")
    spec = importlib.util.spec_from_file_location(f"ppbench.benchmarks.{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ParityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        shutil.copytree(Path(ppbench.__file__).parent, root / "ppbench")
        subprocess.run(
            ["git", "apply", Path(__file__).with_name("upstream.patch").resolve()],
            cwd=root,
            check=True,
        )
        self.factory = patched_module(root, "model_list")
        self.harness = patched_module(root, "harness")
        self.puzzle = Puzzle.from_url(load_dataset("golden")[0]["puzzlink_url"])

    async def test_settings(self):
        with patch.dict(
            os.environ, {"DEEPSEEK_API_KEY": "fake", "PPBENCH_MOCK_PORT": ""}
        ):
            for model in (self.factory.get_model(MODEL), make_model()):
                self.addAsyncCleanup(model.client.close)
                self.assertEqual(
                    str(model.client.base_url).rstrip("/"), "https://api.deepseek.com"
                )
                self.assertEqual(model.model_name, "deepseek-flash")
                self.assertEqual(model.client.max_retries, 0)
                self.assertEqual(model.client.timeout, 1800)
                self.assertEqual(
                    model.settings,
                    {"timeout": 1800, "extra_body": {"max_tokens": 131072}},
                )
        defaults = inspect.signature(self.harness.run_strategy).parameters
        self.assertEqual(defaults["max_retries"].default, SETTINGS["max_retries"])
        self.assertEqual(defaults["request_timeout"].default, SETTINGS["timeout_sec"])
        self.assertEqual(SETTINGS["max_retries"], 3)

    async def test_retry_requests(self):
        # The same 429 and empty reply should consume exactly two outer attempts.
        expected = DirectAskStrategy().build_agent(self.puzzle, None, "x")
        (system,) = expected.agent._system_prompts
        instruction = (
            f"<!-- PPBENCH_SYSTEM_PROMPT_BEGIN -->\n{system}\n<!-- PPBENCH_SYSTEM_PROMPT_END -->\n"
            f"<!-- PPBENCH_USER_PROMPT_BEGIN -->\n{expected.prompt}\n<!-- PPBENCH_USER_PROMPT_END -->\n"
            "Do not send this line."
        )
        bodies = []

        def respond(request):
            bodies.append(request.content)
            if len(bodies) == 1:
                return httpx.Response(
                    429, json={"error": {"message": "retry after 0 s"}}
                )
            content = "" if len(bodies) == 2 else "[]"
            chunk = {
                "id": "test",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "empty" if not content else "success",
                "choices": [
                    {
                        "index": 0,
                        "delta": {"role": "assistant", "content": content},
                        "finish_reason": "length" if content else "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 3,
                    "total_tokens": 13,
                },
            }
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
            )

        def client(**kwargs):
            return AsyncOpenAI(
                **kwargs,
                http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
            )

        with (
            patch.dict(os.environ, {"PPBENCH_MOCK_PORT": "1"}),
            patch("ppbench_adapter.parity.AsyncOpenAI", client),
        ):
            model = make_model()
            self.addAsyncCleanup(model.client.close)
            attempts = record_requests()
            result = await run_strategy(
                PromptStrategy(instruction),
                self.puzzle,
                model,
                MODEL,
                max_retries=SETTINGS["max_retries"],
                request_timeout=SETTINGS["timeout_sec"],
            )
        self.assertIsNone(result.summary.error_type)
        self.assertEqual(result.detail_data["raw_output"], "[]")
        self.assertEqual(len(bodies), 3)
        self.assertEqual(len(set(bodies)), 1)
        self.assertEqual(attempts[0]["status"], 429)
        self.assertEqual(attempts[1]["error"], "UnexpectedModelBehavior")
        self.assertEqual([a.get("model") for a in attempts], [None, "empty", "success"])
        metrics = summarize(attempts)
        self.assertEqual(metrics["finish_reason"], "length")
        # Both the empty and the truncated reply have billable usage.
        self.assertEqual(metrics["input_tokens"], 20)
        self.assertEqual(metrics["output_tokens"], 6)


if __name__ == "__main__":
    unittest.main()
