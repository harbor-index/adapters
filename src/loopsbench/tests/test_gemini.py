"""Exercise the shared terminal loop without credentials or a model call."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch


class GeminiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        filename = Path(__file__).parents[1] / "parity_agents/gemini_terminal.py"
        spec = importlib.util.spec_from_file_location("gemini_terminal", filename)
        self.agent = importlib.util.module_from_spec(spec)
        httpx = Mock()
        httpx.AsyncClient.return_value = AsyncMock()
        self.client = httpx.AsyncClient.return_value.__aenter__.return_value
        with patch.dict(sys.modules, httpx=httpx):
            spec.loader.exec_module(self.agent)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.execute = AsyncMock(return_value="exit 0\n" + "z" * 9000)

    @staticmethod
    def response(command, finish="STOP"):
        reply = Mock()
        reply.json.return_value = {
            "usageMetadata": {"promptTokenCount": 10, "totalTokenCount": 17},
            "candidates": [{"finishReason": finish, "content": {
                "role": "model", "parts": [{"text": json.dumps({"command": command})}],
            }}],
        }
        return reply

    @patch.dict(os.environ, GEMINI_API_KEY="dummy-placeholder", LOOPSBENCH_GEMINI_STEPS="48")
    async def test_loop_preserves_prompt_and_keeps_key_out_of_execution_and_log(self):
        self.client.post.side_effect = [self.response("echo 'hello'"), self.response("DONE")]
        prompt = "original\n  line two"
        cost = await self.agent.solve(prompt, self.execute, self.directory)
        self.assertEqual(cost, [20, 14])
        self.execute.assert_awaited_once()
        self.assertNotIn("dummy-placeholder", self.execute.await_args.args[0])
        last = self.client.post.await_args.kwargs
        self.assertEqual(last["headers"]["x-goog-api-key"], "dummy-placeholder")
        contents = last["json"]["contents"]
        self.assertEqual(contents[0]["parts"][0]["text"], prompt)
        self.assertEqual(contents[-1]["parts"][0]["text"], "exit 0\n" + "z" * 3993 + "\n...\n" + "z" * 4000)
        raw = (self.directory / "gemini.jsonl").read_text()
        self.assertNotIn("dummy-placeholder", raw)
        self.assertIn(hashlib.sha256(prompt.encode()).hexdigest(), raw)

    @patch.dict(os.environ, GEMINI_API_KEY="dummy-placeholder", LOOPSBENCH_GEMINI_STEPS="48")
    async def test_truncated_output_never_executes(self):
        self.client.post.return_value = self.response("echo incomplete", "MAX_TOKENS")
        with self.assertRaisesRegex(ValueError, "MAX_TOKENS"):
            await self.agent.solve("task", self.execute, self.directory)
        self.execute.assert_not_awaited()

    @patch.dict(os.environ, GEMINI_API_KEY="dummy-placeholder", LOOPSBENCH_GEMINI_STEPS="48")
    async def test_budget_is_bounded(self):
        self.client.post.return_value = self.response("true")
        await self.agent.solve("task", self.execute, self.directory)
        self.assertEqual(self.client.post.await_count, 48)
        self.assertEqual(self.execute.await_count, 48)

        last = self.client.post.await_args.kwargs["json"]["contents"]
        self.assertEqual(last[0]["parts"][0]["text"], "task")
        self.assertIn("Turn 48/48", last[-1]["parts"][-1]["text"])
        self.assertLess(len(last), 12)

    @patch.dict(os.environ, GEMINI_API_KEY="dummy-placeholder", LOOPSBENCH_GEMINI_STEPS="2")
    async def test_custom_budget(self):
        self.client.post.return_value = self.response("true")
        await self.agent.solve("task", self.execute, self.directory)
        self.assertEqual(self.client.post.await_count, 2)
        data = (self.directory / "gemini.jsonl").read_text().splitlines()
        self.assertEqual(json.loads(data[0])["max_steps"], 2)
        self.assertEqual(json.loads(data[-1]), {"stop": "turn_limit", "turns": 2})

    @patch.dict(os.environ, LOOPSBENCH_GEMINI_STEPS="0")
    async def test_invalid_budget_makes_no_request(self):
        with self.assertRaisesRegex(ValueError, "LOOPSBENCH_GEMINI_STEPS"):
            await self.agent.solve("task", self.execute, self.directory)
        self.client.post.assert_not_awaited()
