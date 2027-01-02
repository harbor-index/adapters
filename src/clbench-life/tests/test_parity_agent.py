"""Run the parity agent against a local stand-in for the model API.

Skipped without Harbor. To include it: uv run --with harbor pytest
"""

import asyncio
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest

pytest.importorskip("harbor")

from harbor.models.agent.context import AgentContext

from clbench_life import parity_agent
from clbench_life.parity_agent import TRIES, ApiError, CLBenchLifeLLM

FILES = {"01_user.md": "Notes\r\n<|TASK|> Who?", "02_assistant.md": "Ann.", "03_user.md": "Really – 😀?"}
MESSAGES = [
    {"role": "user", "content": "Notes\r\n<|TASK|> Who?"},
    {"role": "assistant", "content": "Ann."},
    {"role": "user", "content": "Really – 😀?"},
]


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, self.headers["Authorization"], body))
        status, message = self.server.replies.pop(0)
        reply = {"id": "1", "object": "chat.completion", "created": 0, "model": "m-1", "choices": [],
                 "usage": {"prompt_tokens": 7, "completion_tokens": 5, "total_tokens": 12, "cost": 0.25}}  # fmt: skip
        if message is not None:
            reply["choices"] = [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", **message}}]
        payload = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class Container:
    """The two calls the agent makes on the task's environment."""

    answer = None

    async def download_dir(self, source_dir, target_dir):
        assert source_dir == "/app/messages"
        for name, content in FILES.items():
            (Path(target_dir) / name).write_bytes(content.encode("utf-8"))

    async def upload_file(self, source_path, target_path):
        assert target_path == "/app/answer.md"
        self.answer = Path(source_path).read_bytes().decode("utf-8")


class ParityAgentTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.logs = Path(temp.name)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        self.server.seen, self.server.replies = [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        env = {"MODEL_API_KEY": "test-key", "MODEL_BASE_URL": f"http://127.0.0.1:{self.server.server_port}/v1"}
        for change in (patch.dict("os.environ", env), patch.object(parity_agent, "RETRY_SEC", 0)):
            change.start()
            self.addCleanup(change.stop)

    def ask(self, *replies):
        self.server.replies[:] = replies
        agent, container, context = CLBenchLifeLLM(self.logs, "m"), Container(), AgentContext()
        # Without the client's own retries, each try is one request and there is no waiting.
        agent._client = agent._client.with_options(max_retries=0)
        asyncio.run(agent.run("the instruction is not used", container, context))
        return container.answer, context

    def test_one_request_and_the_whole_reply(self):
        text = "Ann – I think.\r\n\n"
        answer, context = self.ask((200, {"content": text}))
        self.assertEqual(answer, text)
        self.assertEqual((context.n_input_tokens, context.n_output_tokens, context.cost_usd), (7, 5, 0.25))
        body = {"model": "m", "messages": MESSAGES}
        self.assertEqual(self.server.seen, [("/v1/chat/completions", "Bearer test-key", body)])

    def test_reply_without_text_is_an_empty_answer(self):
        self.assertEqual(self.ask((200, {"content": None}))[0], "")

    def test_errors_are_retried(self):
        answer, _ = self.ask((429, None), (200, None), (200, {"content": "Ann"}))
        self.assertEqual((answer, len(self.server.seen)), ("Ann", 3))

    def test_outage_is_an_error_not_an_answer(self):
        with self.assertRaises(ApiError):
            self.ask(*[(500, None)] * TRIES)
        self.assertEqual(len(self.server.seen), TRIES)
        self.assertFalse((self.logs / "answer.md").exists())

    def test_missing_message_is_an_error_not_an_answer(self):
        with patch.dict(FILES, clear=True), self.assertRaisesRegex(ApiError, "not complete"):
            self.ask()
        self.assertEqual(self.server.seen, [])

    def test_failed_copy_is_an_error_not_an_answer(self):
        for name in ("download_dir", "upload_file"):
            broken = patch.object(Container, name, side_effect=RuntimeError("no space left on device"))
            with self.subTest(name), broken, self.assertRaises(ApiError):
                self.ask((200, {"content": "Ann"}))

    def test_replay_saves_upstreams_reply_without_a_request(self):
        outputs = self.logs / "run1.jsonl"
        with patch.dict("os.environ", {"MODEL_API_KEY": "", "OPENAI_API_KEY": ""}):
            for messages, reply, saved in (
                (MESSAGES, "Ann – I think.\r\n", "Ann – I think.\r\n"),
                (MESSAGES, None, ""),
                (MESSAGES[:1], "Ann", None),  # another conversation
            ):
                outputs.write_text(json.dumps({"messages": messages, "model_output": reply}) + "\n")
                agent, container = CLBenchLifeLLM(self.logs, "m", replay=str(outputs)), Container()
                run = agent.run("the instruction is not used", container, AgentContext())
                if saved is None:
                    with self.assertRaisesRegex(ApiError, "no reply to this task's conversation"):
                        asyncio.run(run)
                else:
                    asyncio.run(run)
                self.assertEqual(container.answer, saved)
        self.assertEqual(self.server.seen, [])

    def test_client_is_set_up_like_upstreams(self):
        client = CLBenchLifeLLM(self.logs, "m")._client
        self.assertEqual((client.timeout.read, client.max_retries), (600, 2))

    def test_missing_key_is_reported(self):
        with patch.dict("os.environ", {"MODEL_API_KEY": "", "OPENAI_API_KEY": ""}), self.assertRaises(ValueError):
            CLBenchLifeLLM(self.logs, "m")


if __name__ == "__main__":
    unittest.main()
