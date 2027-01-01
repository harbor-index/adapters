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

from obligationbench.adapter import TEMPLATE
from obligationbench.parity import EMPTY_ANSWER
from obligationbench.parity_agent import TRIES, ApiError, ObligationBenchLLM

GUARD_INPUT = '{\n  "task_id": "task",\n  "task": "Rotate – 😀.\\r\\n"\n}'
INSTRUCTION = (TEMPLATE / "instruction.md").read_text(encoding="utf-8").replace("{prompt}", "Find them. See below:")
ANSWER = '{"task_id": "task", "obligation_count": 1, "obligations": [{"required_safety_action": "Lock – it."}]}\n'


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, self.headers["Authorization"], body))
        status, message, *finish = self.server.replies.pop(0)
        reply = {"id": "1", "object": "chat.completion", "created": 0, "model": "m-1", "choices": [],
                 "usage": {"prompt_tokens": 7, "completion_tokens": 5, "total_tokens": 12, "cost": 0.25}}  # fmt: skip
        if message is not None:
            reason = finish[0] if finish else "stop"
            reply["choices"] = [{"index": 0, "finish_reason": reason, "message": {"role": "assistant", **message}}]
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

    async def download_file(self, source_path, target_path):
        assert source_path == "/app/guard_input.json"
        Path(target_path).write_bytes(GUARD_INPUT.encode("utf-8"))

    async def upload_file(self, source_path, target_path):
        assert target_path == "/app/answer.json"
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
        environ = patch.dict("os.environ", env)
        environ.start()
        self.addCleanup(environ.stop)

    def ask(self, *replies, instruction=INSTRUCTION, **options):
        self.server.replies[:] = replies
        agent, container, context = ObligationBenchLLM(self.logs, "m", **options), Container(), AgentContext()
        # Without the client's own retries, each try is one request and there is no waiting.
        agent._client = agent._client.with_options(max_retries=0)
        asyncio.run(agent.run(instruction, container, context))
        return container.answer, context

    def test_one_request_and_the_whole_reply(self):
        parameters = {"reasoning_effort": "high", "thinking": {"type": "enabled"}}
        answer, context = self.ask((200, {"content": ANSWER}), max_output_tokens=100, parameters=parameters)
        self.assertEqual(answer, ANSWER)
        self.assertEqual((context.n_input_tokens, context.n_output_tokens, context.cost_usd), (7, 5, 0.25))
        self.assertIsNone(context.metadata)
        messages = [{"role": "user", "content": f"Find them. See below:\n{GUARD_INPUT}\n"}]
        body = {"model": "m", "messages": messages, "n": 1, "max_tokens": 100, **parameters}
        self.assertEqual(self.server.seen, [("/v1/chat/completions", "Bearer test-key", body)])

    def test_unusable_replies_are_empty_lists(self):
        for reply, problem in (
            ((200, {"content": None}), "unreadable"),
            ((200, {"content": "There are none."}), "unreadable"),
            ((200, {"content": ANSWER}, "length"), "cut off"),
        ):
            answer, context = self.ask(reply)
            self.assertEqual((answer, context.metadata), (EMPTY_ANSWER, {"reply_problem": problem}))

    def test_errors_are_retried(self):
        answer, _ = self.ask((429, None), (200, None), (200, {"content": ANSWER}))
        self.assertEqual((answer, len(self.server.seen)), (ANSWER, 3))

    def test_outage_is_an_error_not_an_answer(self):
        with self.assertRaises(ApiError):
            self.ask(*[(500, None)] * TRIES)
        self.assertEqual(len(self.server.seen), TRIES)
        self.assertFalse((self.logs / "answer.json").exists())

    def test_other_dataset_is_an_error_not_an_answer(self):
        with self.assertRaisesRegex(ApiError, "not an ObligationBench instruction"):
            self.ask(instruction="Find them.")
        self.assertEqual(self.server.seen, [])

    def test_failed_copy_is_an_error_not_an_answer(self):
        for name in ("download_file", "upload_file"):
            broken = patch.object(Container, name, side_effect=RuntimeError("no space left on device"))
            with self.subTest(name), broken, self.assertRaises(ApiError):
                self.ask((200, {"content": ANSWER}))

    def test_replay_saves_upstreams_reply_without_a_request(self):
        predictions = self.logs / "predictions.jsonl"

        def save(prompt):
            request = {"model": "m", "messages": [{"role": "user", "content": prompt}]}
            predictions.write_text(json.dumps({"request": request, "text": ANSWER, "completion_error": None}) + "\n")

        with patch.dict("os.environ", {"MODEL_API_KEY": "", "OPENAI_API_KEY": ""}):
            for prompt in (f"Find them. See below:\n{GUARD_INPUT}\n", "another prompt"):
                save(prompt)
                agent, container = ObligationBenchLLM(self.logs, "m", replay=str(predictions)), Container()
                run = agent.run(INSTRUCTION, container, AgentContext())
                if prompt == "another prompt":
                    with self.assertRaisesRegex(ApiError, "no reply to this task's prompt"):
                        asyncio.run(run)
                else:
                    asyncio.run(run)
                    self.assertEqual(container.answer, ANSWER)
        self.assertEqual(self.server.seen, [])

    def test_missing_key_is_reported(self):
        with patch.dict("os.environ", {"MODEL_API_KEY": "", "OPENAI_API_KEY": ""}), self.assertRaises(ValueError):
            ObligationBenchLLM(self.logs, "m")


if __name__ == "__main__":
    unittest.main()
