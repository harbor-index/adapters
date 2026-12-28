"""Offline request fidelity and agent-boundary tests. No model requests."""

import hashlib
import json
import os
import unittest
from functools import partial
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from cmt_benchmark.adapter import SYSTEM_INSTRUCTION
from cmt_benchmark.single_turn import (
    OPENROUTER_URL,
    PARITY_PROFILE,
    ConfigurationError,
    completion_options,
    make_client,
    request_for,
    request_hash,
)

PROMPT = " \n  Find ΔE.\n\nKeep this whitespace. \t\n"
INSTRUCTION = (
    SYSTEM_INSTRUCTION
    + "\n\n"
    + PROMPT
    + "\n\nWrite your complete response to /logs/artifacts/answer.txt.\n"
)
REQUEST = {
    "model": "local-model",
    "messages": [
        {"role": "system", "content": SYSTEM_INSTRUCTION},
        {"role": "user", "content": PROMPT},
    ],
}


class RequestTests(unittest.TestCase):
    def test_exact_messages_with_and_without_final_newline(self):
        for text in [INSTRUCTION, INSTRUCTION[:-1]]:
            self.assertEqual(request_for(text, "local-model"), REQUEST)
        self.assertEqual(completion_options(None), {})

    def test_invalid_wrapper_or_model(self):
        for text in [
            INSTRUCTION + "\n",
            INSTRUCTION + "Extra guidance",
            "Extra guidance\n" + INSTRUCTION,
            INSTRUCTION.replace("complete response", "response"),
            INSTRUCTION.replace(PROMPT, ""),
            INSTRUCTION + INSTRUCTION,
        ]:
            with self.subTest(text=text), self.assertRaises(ConfigurationError):
                request_for(text, "local-model")
        for name in ["", " ", "model ", "a\nb"]:
            with self.subTest(name=name), self.assertRaises(ConfigurationError):
                request_for(INSTRUCTION, name)
        with self.assertRaises(ConfigurationError):
            completion_options("deepinfra")

    def test_invalid_connection_settings(self):
        for base in [
            "",
            "http://localhost",
            "https://user:pass@host",
            "https://host/?q=test",
            "https://host/#fragment",
            "https://[broken",
            "https://bad host",
            "https://host:65536",
            "https://host:0",
        ]:
            with (
                self.subTest(base=base),
                patch.dict(os.environ, CMT_BASE_URL=base, CMT_API_KEY="offline"),
                self.assertRaises(ConfigurationError),
            ):
                make_client()
        with (
            patch.dict(
                os.environ, CMT_BASE_URL="https://other.invalid", CMT_API_KEY="offline"
            ),
            self.assertRaises(ConfigurationError),
        ):
            make_client(PARITY_PROFILE)


HAS_RUNTIME = find_spec("harbor") is not None and find_spec("openai") is not None
if HAS_RUNTIME:
    # Harbor imports LiteLLM, which otherwise downloads prices at import time.
    with patch.dict(os.environ, LITELLM_LOCAL_MODEL_COST_MAP="True"):
        from cmt_benchmark.agent import CMTAgent


@unittest.skipUnless(HAS_RUNTIME, "Needs Harbor runtime")
class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_failures_do_not_score_as_missing(self):
        import httpx
        import openai
        from harbor.agents.installed.base import AgentAuthenticationError, ApiError
        from harbor.models.agent.context import AgentContext
        from harbor.models.trial.error_policy import policy_for

        request = httpx.Request("POST", OPENROUTER_URL)
        denied = openai.AuthenticationError(
            "private diagnostic",
            response=httpx.Response(401, request=request),
            body=None,
        )
        for failure, expected in (
            (openai.APITimeoutError(request=request), ApiError),
            (
                openai.APIStatusError(
                    "payment", response=httpx.Response(402, request=request), body=None
                ),
                ApiError,
            ),
            (
                openai.ConflictError(
                    "conflict", response=httpx.Response(409, request=request), body=None
                ),
                ApiError,
            ),
            (denied, AgentAuthenticationError),
        ):
            with (
                self.subTest(failure=type(failure).__name__),
                TemporaryDirectory() as tmp,
                patch(
                    "cmt_benchmark.agent.make_client", return_value=AsyncMock()
                ) as client,
            ):
                client.return_value.chat.completions.create.side_effect = failure
                agent = CMTAgent(logs_dir=Path(tmp), model_name="local-model")
                env = AsyncMock()
                with self.assertRaises(expected) as raised:
                    await agent.run(INSTRUCTION, env, AgentContext())
                policy = policy_for(type(raised.exception).__name__)
                self.assertFalse(policy.has_valid_reward)
                self.assertEqual(policy.should_retry, expected is ApiError)
                self.assertNotIn("private diagnostic", str(raised.exception))
                env.upload_file.assert_not_awaited()

    async def test_malformed_completion_is_not_a_scored_miss(self):
        from harbor.agents.installed.base import ApiError
        from harbor.models.agent.context import AgentContext
        from harbor.models.trial.error_policy import policy_for

        for choices in (
            [],
            [SimpleNamespace(message=None)],
            [
                SimpleNamespace(
                    finish_reason="stop", message=SimpleNamespace(content=None)
                )
            ],
            [
                SimpleNamespace(
                    finish_reason="stop", message=SimpleNamespace(content="\ud800")
                )
            ],
        ):
            with (
                self.subTest(choices=choices),
                TemporaryDirectory() as tmp,
                patch(
                    "cmt_benchmark.agent.make_client", return_value=AsyncMock()
                ) as client,
            ):
                client.return_value.chat.completions.create.return_value = (
                    SimpleNamespace(choices=choices, usage=None, model="local-model")
                )
                agent = CMTAgent(logs_dir=Path(tmp), model_name="local-model")
                env = AsyncMock()
                with self.assertRaises(ApiError) as raised:
                    await agent.run(INSTRUCTION, env, AgentContext())
                self.assertFalse(
                    policy_for(type(raised.exception).__name__).has_valid_reward
                )
                env.upload_file.assert_not_awaited()

    async def test_output_limit_preserves_metadata_without_answer_bytes(self):
        from harbor.agents.installed.base import OutputTokenExceededError
        from harbor.models.agent.context import AgentContext
        from harbor.models.trial.error_policy import policy_for

        options = completion_options(PARITY_PROFILE)
        extra = options.pop("extra_body")
        for content in (None, ""):
            with (
                self.subTest(content=content),
                TemporaryDirectory() as tmp,
                patch(
                    "cmt_benchmark.agent.make_client", return_value=AsyncMock()
                ) as client,
            ):
                message = SimpleNamespace(content=content, refusal=None)
                client.return_value.chat.completions.create.return_value = (
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(message=message, finish_reason="length")
                        ],
                        usage=SimpleNamespace(
                            prompt_tokens=17, completion_tokens=65536
                        ),
                        model="served-model",
                    )
                )
                agent = CMTAgent(
                    logs_dir=Path(tmp), model_name="local-model", profile=PARITY_PROFILE
                )
                env, context = AsyncMock(), AgentContext()
                if content is None:
                    with self.assertRaises(OutputTokenExceededError) as raised:
                        await agent.run(INSTRUCTION, env, context)
                    policy = policy_for(type(raised.exception).__name__)
                    self.assertTrue(policy.has_valid_reward and policy.should_grade)
                    self.assertFalse(policy.should_retry)
                    env.upload_file.assert_not_awaited()
                else:
                    await agent.run(INSTRUCTION, env, context)
                    path = Path(tmp) / "answer.txt"
                    self.assertEqual(path.read_bytes(), b"")
                    env.upload_file.assert_awaited_once_with(
                        path, "/logs/artifacts/answer.txt"
                    )
                self.assertEqual(
                    (context.n_input_tokens, context.n_output_tokens), (17, 65536)
                )
                self.assertEqual(
                    context.metadata,
                    {
                        "profile": PARITY_PROFILE,
                        "served_model": "served-model",
                        "finish_reason": "length",
                        "request_sha256": request_hash(REQUEST),
                        "wire_sha256": request_hash({**REQUEST, **options, **extra}),
                    },
                )

    async def test_refusal_and_artifact_delivery(self):
        from harbor.agents.computer_1.runtime import RuntimeRequestError
        from harbor.agents.installed.base import AgentSafetyRefusalError
        from harbor.models.agent.context import AgentContext
        from harbor.models.trial.error_policy import policy_for

        message = SimpleNamespace(content=None, refusal="I cannot answer this.")
        choice = SimpleNamespace(message=message, finish_reason="stop")
        with (
            TemporaryDirectory() as tmp,
            patch(
                "cmt_benchmark.agent.make_client", return_value=AsyncMock()
            ) as client,
        ):
            client.return_value.chat.completions.create.return_value = SimpleNamespace(
                choices=[choice], usage=None, model="local-model"
            )
            agent = CMTAgent(logs_dir=Path(tmp), model_name="local-model")
            env = AsyncMock()
            await agent.run(INSTRUCTION, env, AgentContext())
            answer = Path(tmp) / "answer.txt"
            self.assertEqual(answer.read_text(), message.refusal)
            env.upload_file.assert_awaited_once_with(
                answer, "/logs/artifacts/answer.txt"
            )

            message.refusal = None
            choice.finish_reason = "content_filter"
            with self.assertRaises(AgentSafetyRefusalError) as refusal:
                await agent.run(INSTRUCTION, env, AgentContext())
            policy = policy_for(type(refusal.exception).__name__)
            self.assertTrue(policy.has_valid_reward and policy.should_grade)
            self.assertFalse(policy.should_retry)

            message.content = "completed"
            choice.finish_reason = "stop"
            env.upload_file.side_effect = TimeoutError("upload failed")
            with self.assertRaises(RuntimeRequestError) as transfer:
                await agent.run(INSTRUCTION, env, AgentContext())
            self.assertEqual(answer.read_text(), message.content)
            policy = policy_for(type(transfer.exception).__name__)
            self.assertFalse(policy.should_grade or policy.has_valid_reward)
            self.assertTrue(policy.should_retry)

            env.upload_file.reset_mock()
            with (
                patch.object(Path, "write_bytes", side_effect=OSError("disk full")),
                self.assertRaises(RuntimeRequestError),
            ):
                await agent.run(INSTRUCTION, env, AgentContext())
            env.upload_file.assert_not_awaited()

    async def test_exact_request_and_artifact(self):
        import httpx
        from harbor.agents.factory import AgentFactory
        from harbor.models.agent.context import AgentContext
        from harbor.models.trial.config import AgentConfig
        from openai import AsyncOpenAI

        answer = " \n$\\boxed{ΔE}$\n"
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
            calls = []

            async def respond(request, calls=calls):
                calls.append((str(request.url), json.loads(request.content)))
                return httpx.Response(
                    200,
                    request=request,
                    json={
                        "id": "offline",
                        "object": "chat.completion",
                        "created": 0,
                        "model": "local-model",
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "stop",
                                "message": {"role": "assistant", "content": answer},
                            }
                        ],
                        "usage": {
                            "prompt_tokens": 31,
                            "completion_tokens": 7,
                            "total_tokens": 38,
                        },
                    },
                )

            # Inject the transport at the SDK boundary, even if its default
            # client uses a different HTTP implementation.
            http_client = httpx.AsyncClient(
                transport=httpx.MockTransport(respond), trust_env=False
            )
            with (
                self.subTest(profile=profile),
                TemporaryDirectory() as tmp,
                patch.dict(
                    os.environ, CMT_BASE_URL=OPENROUTER_URL, CMT_API_KEY="offline"
                ),
                patch(
                    "openai.AsyncOpenAI", partial(AsyncOpenAI, http_client=http_client)
                ),
                patch(
                    "socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")
                ),
                patch(
                    "socket.socket.connect",
                    side_effect=AssertionError("Unexpected network"),
                ),
            ):
                config = AgentConfig(
                    name="cmt_benchmark.agent:CMTAgent",
                    model_name="local-model",
                    kwargs={"profile": profile} if profile else {},
                    skip_model_parsing=True,
                )
                agent = AgentFactory.create_agent_from_config(
                    config, logs_dir=Path(tmp)
                )
                self.assertEqual(
                    (agent.name(), agent.version()), ("cmt-single-turn", "0.1.1")
                )
                env, context = AsyncMock(), AgentContext()
                await agent.setup(env)
                await agent.run(INSTRUCTION, env, context)
                self.assertEqual(
                    calls,
                    [(OPENROUTER_URL + "/chat/completions", {**REQUEST, **extra})],
                )
                path = Path(tmp) / "answer.txt"
                env.upload_file.assert_awaited_once_with(
                    path, "/logs/artifacts/answer.txt"
                )
                self.assertEqual(path.read_bytes(), answer.encode())
                self.assertEqual(
                    (context.n_input_tokens, context.n_output_tokens), (31, 7)
                )
                self.assertEqual(
                    context.metadata["answer_sha256"],
                    hashlib.sha256(answer.encode()).hexdigest(),
                )
                self.assertEqual(
                    context.metadata["wire_sha256"], request_hash({**REQUEST, **extra})
                )
                self.assertEqual(
                    context.metadata["request_sha256"], request_hash(REQUEST)
                )

    async def test_reject_before_inference(self):
        from harbor.agents.installed.base import (
            AgentAuthenticationError,
            ModelNotFoundError,
        )
        from harbor.models.trial.error_policy import policy_for

        for kwargs in [
            {"profile": "bad"},
            {"temperature": 0},
            {"reasoning_effort": "medium"},
        ]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                CMTAgent.preflight(kwargs)
        for instruction, model, key, error in [
            (INSTRUCTION, None, "offline", ModelNotFoundError),
            (INSTRUCTION + "extra", "local", "offline", AgentAuthenticationError),
            (INSTRUCTION, "local", "", AgentAuthenticationError),
            (INSTRUCTION, "local", "invalid key", AgentAuthenticationError),
        ]:
            with (
                self.subTest(model=model, error=error),
                patch.dict(os.environ, CMT_API_KEY=key, CMT_BASE_URL=OPENROUTER_URL),
                patch("openai.AsyncOpenAI") as client,
            ):
                agent = CMTAgent(
                    logs_dir=Path("."), model_name=model, skip_model_parsing=True
                )
                with self.assertRaises(error):
                    await agent.run(instruction, None, None)
                client.assert_not_called()
                policy = policy_for(error.__name__)
                self.assertFalse(
                    policy.should_grade
                    or policy.should_retry
                    or policy.has_valid_reward
                )
