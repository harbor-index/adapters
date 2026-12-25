"""Tests for the parity agent that sends one official-format request per task."""

import asyncio
import os
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mmsi_bench.prompt import official_prompt, render_instruction

HAS_RUNTIME = all(find_spec(m) is not None for m in ("harbor", "openai", "PIL"))
if HAS_RUNTIME:
    with patch.dict(os.environ, LITELLM_LOCAL_MODEL_COST_MAP="True"):
        import httpx
        import openai
        from harbor.agents.installed.base import AgentAuthenticationError, UnknownApiError
        from harbor.models.agent.context import AgentContext
        from harbor.models.trial.error_policy import ERROR_POLICIES

        from mmsi_bench import parity_agent
        from mmsi_bench.official_request import image_url
        from mmsi_bench.parity_agent import MMSIParityAgent, NoAnswerError, complete_with_retry

    from tests.test_official_request import make_image

PATHS = ["/app/images/mmsi-bench-7-1.jpg", "/app/images/mmsi-bench-7-2.png"]
QUESTION = "Which is closer?\nOptions: A: chair, B: door, C: lamp, D: table"


def rate_limit_error():
    response = httpx.Response(429, request=httpx.Request("POST", "http://x"))
    return openai.RateLimitError("rate limited", response=response, body=None)


class FakeClient:
    """Returns the given outcomes in order, repeating the last one."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []
        self.closed = False
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **payload):
        self.calls.append(payload)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=outcome), finish_reason="stop")],
            model="gpt-4.1-2025-04-14",
            usage=SimpleNamespace(prompt_tokens=2000, completion_tokens=5),
        )

    def close(self):
        self.closed = True


class FakeEnvironment:
    def __init__(self, files):
        self.files = files
        self.uploads = {}

    async def download_file(self, source_path, target_path):
        Path(target_path).write_bytes(self.files[source_path])

    async def upload_file(self, source_path, target_path):
        self.uploads[target_path] = Path(source_path).read_bytes()


@unittest.skipUnless(HAS_RUNTIME, "Needs Harbor, openai and Pillow")
class RetryTests(unittest.TestCase):
    def test_retry_success_third_attempt(self):
        client, sleeps = FakeClient(["", None, "``C``"]), []
        answer, resp, attempts = complete_with_retry(client, {"model": "m"}, sleep=sleeps.append, rand=lambda: 0.5)
        self.assertEqual((answer, attempts), ("``C``", 3))
        self.assertEqual(resp.choices[0].message.content, "``C``")
        self.assertEqual(sleeps, [5.0, 5.0])  # random() * wait 5 * 2, as upstream

    def test_retry_all_empty_raises_no_answer(self):
        # The harness records its fail message here (vlmeval/api/base.py line 266).
        client, sleeps = FakeClient([""]), []
        with self.assertRaises(NoAnswerError) as ctx:
            complete_with_retry(client, {"model": "m"}, sleep=sleeps.append, rand=lambda: 0.0)
        self.assertEqual((len(client.calls), len(sleeps)), (10, 9))
        self.assertIsNone(ctx.exception.last_error)
        self.assertIn("empty reply", str(ctx.exception))

    def test_retry_all_errors_raises_no_answer_with_last_error(self):
        client, sleeps = FakeClient([rate_limit_error()]), []
        with self.assertRaises(NoAnswerError) as ctx:
            complete_with_retry(client, {"model": "m"}, sleep=sleeps.append, rand=lambda: 0.0)
        self.assertEqual((len(client.calls), len(sleeps)), (10, 9))
        self.assertIsInstance(ctx.exception.last_error, openai.RateLimitError)
        self.assertIn("RateLimitError (429)", str(ctx.exception))

    def test_retry_error_then_empty_reports_the_last_attempt(self):
        client = FakeClient([rate_limit_error()] * 9 + [""])
        with self.assertRaises(NoAnswerError) as ctx:
            complete_with_retry(client, {"model": "m"}, sleep=lambda _: None, rand=lambda: 0.0)
        self.assertIsNone(ctx.exception.last_error)
        self.assertIn("empty reply", str(ctx.exception))


@unittest.skipUnless(HAS_RUNTIME, "Needs Harbor, openai and Pillow")
class RunTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL"):
            os.environ.pop(name, None)
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.images = {PATHS[0]: make_image("JPEG"), PATHS[1]: make_image("PNG")}
        self.env = FakeEnvironment(self.images)
        self.agent = MMSIParityAgent(logs_dir=self.tmp, model_name="gpt-4.1-2025-04-14")
        self.context = AgentContext()

    def tearDown(self):
        self._tmp.cleanup()

    def run_agent(self):
        asyncio.run(self.agent.run(render_instruction(PATHS, QUESTION), self.env, self.context))

    def test_run_end_to_end_with_fake_environment(self):
        client = FakeClient(["``B``"])
        with patch("openai.OpenAI", return_value=client) as make_client:
            self.run_agent()
        self.assertEqual(make_client.call_args.kwargs,
                         {"api_key": None, "base_url": None, "timeout": 66.0, "max_retries": 0})
        self.assertEqual(self.env.uploads, {"/logs/artifacts/answer.txt": b"``B``"})
        self.assertEqual((self.tmp / "answer.txt").read_bytes(), b"``B``")
        self.assertTrue(client.closed)
        [payload] = client.calls
        content = payload["messages"][0]["content"]
        self.assertEqual([item["type"] for item in content], ["image_url", "image_url", "text"])
        self.assertEqual(content[2]["text"], official_prompt(QUESTION))
        for item, path in zip(content, PATHS):
            self.assertEqual(item["image_url"]["url"], image_url(self.images[path], self.tmp, "check"))
        self.assertEqual(self.context.metadata["attempts"], 1)
        self.assertEqual(self.context.metadata["served_model"], "gpt-4.1-2025-04-14")
        self.assertEqual((self.context.n_input_tokens, self.context.n_output_tokens), (2000, 5))

    def assert_failed_call(self, outcome):
        """No answer after 10 attempts: left out like the harness's fail message, never a 0."""
        client = FakeClient([outcome])
        with patch("openai.OpenAI", return_value=client), patch.object(parity_agent, "WAIT", 0):
            with self.assertRaises(UnknownApiError) as ctx:
                self.run_agent()
        self.assertEqual(len(client.calls), 10)
        self.assertEqual(self.env.uploads, {})
        self.assertFalse(ERROR_POLICIES[type(ctx.exception).__name__].has_valid_reward)
        self.assertIn("No answer after 10 attempts", str(ctx.exception))
        return ctx.exception

    def test_run_empty_reply_is_a_failed_call(self):
        self.assert_failed_call("")

    def test_run_missing_content_is_a_failed_call(self):
        self.assert_failed_call(None)

    def test_run_rate_limit_is_a_failed_call(self):
        self.assert_failed_call(rate_limit_error())

    def test_run_timeout_is_a_failed_call(self):
        # Harbor would score AgentTimeoutError as 0; the harness records its fail message.
        self.assert_failed_call(openai.APITimeoutError(request=httpx.Request("POST", "http://x")))

    def test_run_content_filter_is_a_failed_call(self):
        # Harbor would score AgentSafetyRefusalError as 0; the harness records its fail message.
        response = httpx.Response(400, request=httpx.Request("POST", "http://x"))
        error = openai.BadRequestError("filtered", response=response, body={"code": "content_filter"})
        self.assert_failed_call(error)

    def test_run_uses_the_max_tokens_and_timeout_options(self):
        agent = MMSIParityAgent(logs_dir=self.tmp, model_name="deepseek-v4.1-flash", max_tokens=16384, timeout=300)
        client = FakeClient(["``B``"])
        with patch("openai.OpenAI", return_value=client) as make_client:
            asyncio.run(agent.run(render_instruction(PATHS, QUESTION), self.env, self.context))
        self.assertEqual(make_client.call_args.kwargs,
                         {"api_key": None, "base_url": None, "timeout": 330.0, "max_retries": 0})
        self.assertEqual(client.calls[0]["max_tokens"], 16384)
        self.assertEqual((self.context.metadata["max_tokens"], self.context.metadata["timeout"]), (16384, 300))

    def test_defaults_are_the_harness_settings(self):
        self.assertEqual((self.agent.max_tokens, self.agent.timeout), (2048, 60))

    def test_run_takes_the_key_and_endpoint_from_harbor_agent_env(self):
        # Harbor's --agent-env and the job config's agent env reach the agent as extra_env.
        agent = MMSIParityAgent(logs_dir=self.tmp, model_name="deepseek-v4.1-flash",
                                extra_env={"OPENAI_API_KEY": "sk-agent-env", "OPENAI_BASE_URL": "http://127.0.0.1:9/v1"})
        seen = {}

        def answer(client, payload):
            seen["key"], seen["base_url"] = client.api_key, str(client.base_url)
            return "``B``", SimpleNamespace(usage=None, choices=[None], model="m"), 1

        with patch.object(parity_agent, "complete_with_retry", answer):
            asyncio.run(agent.run(render_instruction(PATHS, QUESTION), self.env, self.context))
        self.assertEqual(seen["key"], "sk-agent-env")
        self.assertTrue(seen["base_url"].startswith("http://127.0.0.1:9/v1"), seen["base_url"])

    def test_run_missing_key(self):
        with patch.dict(os.environ):
            os.environ.pop("OPENAI_API_KEY", None)
            with self.assertRaises(AgentAuthenticationError):
                self.run_agent()

    def test_retry_runs_in_thread(self):
        real, called = asyncio.to_thread, []

        async def spy(func, *args, **kwargs):
            called.append(func)
            return await real(func, *args, **kwargs)

        with patch("openai.OpenAI", return_value=FakeClient(["``A``"])):
            with patch("mmsi_bench.parity_agent.asyncio.to_thread", spy):
                self.run_agent()
        self.assertIn(complete_with_retry, called)


if __name__ == "__main__":
    unittest.main()
