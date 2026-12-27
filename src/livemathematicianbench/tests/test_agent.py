"""Check configuration offline, including Harbor's treatment of invalid trials."""

import asyncio
import json
import os
import unittest
from functools import partial
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from livemathematicianbench.single_turn import (
    OPENROUTER_URL,
    PARITY_PROFILE,
    SUFFIX,
    ConfigurationError,
    completion_options,
    make_client,
    request_for,
    request_hash,
)


class RequestSettings(unittest.TestCase):
    def test_single_turn_requires_the_original_instruction(self):
        for instruction in ("Question", "Question" + SUFFIX + "\n\nExtra guidance"):
            with (
                self.subTest(instruction=instruction),
                self.assertRaises(ConfigurationError),
            ):
                request_for(instruction, "model")

    def test_profile_is_explicit(self):
        self.assertEqual(completion_options(None), {})
        with self.assertRaises(ConfigurationError):
            completion_options("unknown")

    @unittest.skipUnless(find_spec("openai"), "Needs the OpenAI SDK")
    def test_validate_connection_before_sending(self):
        for base in (
            "",
            "http://localhost/",
            "https://user:pass@host",
            "https://[broken",
            "https://bad host",
            "https://host:99999",
            "https://host/?key=private",
            "https://host/#fragment",
        ):
            with (
                self.subTest(base=base),
                patch.dict(os.environ, LMB_API_KEY="local", LMB_BASE_URL=base),
                self.assertRaises(ConfigurationError),
            ):
                make_client()
        with (
            patch.dict(
                os.environ, LMB_API_KEY="local", LMB_BASE_URL="https://other.invalid"
            ),
            self.assertRaises(ConfigurationError),
        ):
            make_client(PARITY_PROFILE)


HAS_RUNTIME = find_spec("harbor") is not None and find_spec("openai") is not None
if HAS_RUNTIME:
    with patch.dict(os.environ, LITELLM_LOCAL_MODEL_COST_MAP="True"):
        from livemathematicianbench.agent import SingleTurnAgent


@unittest.skipUnless(HAS_RUNTIME, "Needs the Harbor evaluation runtime")
class AgentTests(unittest.TestCase):
    def test_extra_instructions_stop_before_inference_and_grading(self):
        from harbor.agents.installed.base import AgentAuthenticationError
        from harbor.models.trial.error_policy import policy_for

        agent = SingleTurnAgent(logs_dir=Path("."), model_name="model")
        instruction = "Question" + SUFFIX + "\n\nUse the write_file tool."
        with patch.object(agent, "complete") as complete:
            with self.assertRaisesRegex(
                AgentAuthenticationError, "extra_instructions"
            ) as caught:
                asyncio.run(agent.run(instruction, None, None))
            complete.assert_not_called()
        self.assertIsInstance(caught.exception.__cause__, ConfigurationError)
        policy = policy_for(type(caught.exception).__name__)
        self.assertFalse(policy.should_retry)
        self.assertFalse(policy.should_grade)
        self.assertFalse(policy.has_valid_reward)

    def test_invalid_configuration_is_never_graded(self):
        from harbor.agents.installed.base import (
            AgentAuthenticationError,
            ModelNotFoundError,
        )
        from harbor.models.trial.error_policy import policy_for

        for model, key, url, error in [
            (None, "local", OPENROUTER_URL, ModelNotFoundError),
            ("model", "", OPENROUTER_URL, AgentAuthenticationError),
            ("model", " ", OPENROUTER_URL, AgentAuthenticationError),
            ("model", "local", "", AgentAuthenticationError),
            ("model", "local", "http://invalid", AgentAuthenticationError),
        ]:
            with (
                self.subTest(model=model, url=url),
                patch.dict(os.environ, LMB_API_KEY=key, LMB_BASE_URL=url),
            ):
                agent = SingleTurnAgent(logs_dir=Path("."), model_name=model)
                with self.assertRaises(error) as caught:
                    asyncio.run(agent.run("Test" + SUFFIX, None, None))
                policy = policy_for(type(caught.exception).__name__)
                self.assertFalse(policy.should_retry)
                self.assertFalse(policy.should_grade)
                self.assertFalse(policy.has_valid_reward)

    def test_sdk_sends_original_request_and_optional_profile(self):
        import httpx
        from openai import OpenAI

        request = request_for("Question" + SUFFIX, "local")
        routing = {
            "max_tokens": 65536,
            "provider": {
                "only": ["deepinfra/fp8"],
                "allow_fallbacks": False,
                "require_parameters": True,
                "max_price": {"prompt": 0.2, "completion": 0.6},
            },
        }
        for profile, extra in [(None, {}), (PARITY_PROFILE, routing)]:

            def respond(req, extra=extra):
                self.assertEqual(str(req.url), OPENROUTER_URL + "/chat/completions")
                self.assertEqual(json.loads(req.content), {**request, **extra})
                return httpx.Response(
                    200,
                    request=req,
                    json={
                        "id": "local",
                        "object": "chat.completion",
                        "created": 0,
                        "model": "local",
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "stop",
                                "message": {"role": "assistant", "content": "B"},
                            }
                        ],
                    },
                )

            with (
                self.subTest(profile=profile),
                patch.dict(
                    os.environ, LMB_API_KEY="local", LMB_BASE_URL=OPENROUTER_URL
                ),
                httpx.Client(
                    transport=httpx.MockTransport(respond), trust_env=False
                ) as client,
                patch("openai.OpenAI", partial(OpenAI, http_client=client)),
                patch(
                    "socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")
                ),
                patch(
                    "socket.socket.connect",
                    side_effect=AssertionError("Unexpected network"),
                ),
            ):
                agent = SingleTurnAgent(
                    logs_dir=Path("."), model_name="local", profile=profile
                )
                answer, metadata = agent.complete(request)
                self.assertEqual(answer, "B")
                self.assertEqual(
                    metadata["wire_sha256"], request_hash({**request, **extra})
                )
                self.assertEqual(metadata["profile"], profile)

    def run_trial(self, payload, *, upload_error=None):
        """Use the real SDK parser and Harbor's reward policy with no network."""
        import tempfile
        from unittest.mock import AsyncMock

        import httpx
        import openai
        from harbor.agents.computer_1.runtime import RuntimeRequestError
        from harbor.agents.installed.base import ApiError
        from harbor.models.agent.context import AgentContext
        from harbor.models.trial.result import ExceptionInfo, TrialResult
        from harbor.models.verifier.result import VerifierResult
        from openai import OpenAI

        def respond(req):
            if payload == "timeout":
                raise httpx.ReadTimeout("time budget", request=req)
            if isinstance(payload, int):
                return httpx.Response(payload, json={"error": {"message": "failed"}})
            return httpx.Response(200, json=payload)

        context = AgentContext()
        env = AsyncMock()
        env.upload_file.side_effect = upload_error
        error = None
        with (
            tempfile.TemporaryDirectory() as tmp,
            httpx.Client(
                transport=httpx.MockTransport(respond), trust_env=False
            ) as http,
            patch(
                "livemathematicianbench.agent.make_client",
                return_value=OpenAI(api_key="local", http_client=http, max_retries=0),
            ),
        ):
            agent = SingleTurnAgent(logs_dir=Path(tmp), model_name="local")
            try:
                asyncio.run(agent.run("Question" + SUFFIX, env, context))
            except (
                ApiError,
                RuntimeRequestError,
                openai.OpenAIError,
                TimeoutError,
            ) as exc:
                error = ExceptionInfo.from_exception(exc)
            if upload_error is not None:
                env.upload_file.assert_awaited_once()
            elif error:
                env.upload_file.assert_not_awaited()
            else:
                env.upload_file.assert_awaited_once_with(
                    Path(tmp) / "answer.txt", "/logs/artifacts/answer.txt"
                )
                self.assertEqual(
                    (Path(tmp) / "answer.txt").read_text(),
                    payload["choices"][0]["message"]["content"],
                )

        # Simulate a verifier returning zero even after an agent failure.
        trial = TrialResult.model_construct(
            exception_info=error,
            verifier_result=VerifierResult(rewards={"reward": 0}),
        )
        return error.exception_type if error else None, trial.reward_valid, context

    @staticmethod
    def reply(content, finish="stop", refusal=None):
        return {
            "model": "local",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish,
                    "message": {
                        "role": "assistant",
                        "content": content,
                        "refusal": refusal,
                    },
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
        }

    def test_provider_failures_exclude_a_missing_answer_zero(self):
        for payload, expected in [
            ({}, "UnknownApiError"),
            ({"choices": []}, "UnknownApiError"),
            ({"choices": [{"finish_reason": "stop"}]}, "UnknownApiError"),
            (self.reply(None), "UnknownApiError"),
            (self.reply("A", "error"), "UnknownApiError"),
            (self.reply("A", None), "UnknownApiError"),
            (402, "ApiUsageLimitError"),
            (408, "UnknownApiError"),
            (409, "UnknownApiError"),
            (401, "AuthenticationError"),
            (429, "RateLimitError"),
            (500, "InternalServerError"),
        ]:
            with self.subTest(payload=payload):
                error, valid, _ = self.run_trial(payload)
                self.assertEqual(error, expected)
                self.assertFalse(valid)

    def test_real_model_misses_keep_the_zero(self):
        for payload, expected in [
            (self.reply("B"), None),
            (self.reply(""), None),
            (self.reply("", "length"), None),
            (self.reply(None, "length"), "OutputTokenExceededError"),
            (self.reply(None, refusal="Declined"), "AgentSafetyRefusalError"),
            (self.reply(None, "content_filter"), "AgentSafetyRefusalError"),
            ("timeout", "AgentTimeoutError"),
        ]:
            with self.subTest(payload=payload):
                error, valid, context = self.run_trial(payload)
                self.assertEqual(error, expected)
                self.assertTrue(valid)
                if payload != "timeout":
                    self.assertEqual(context.n_output_tokens, 4)
                    self.assertEqual("answer_sha256" in context.metadata, error is None)

    def test_failed_answer_upload_excludes_the_zero(self):
        error, valid, _ = self.run_trial(self.reply("A"), upload_error=OSError())
        self.assertEqual(error, "RuntimeRequestError")
        self.assertFalse(valid)
