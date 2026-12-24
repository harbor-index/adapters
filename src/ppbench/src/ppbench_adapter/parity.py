"""Chat transport and per-request accounting shared by both parity runners."""

import os
import time
import tomllib
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path

from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIStreamedResponse
from pydantic_ai.providers.openai import AsyncOpenAI, OpenAIProvider
from pydantic_ai.settings import ModelSettings

SETTINGS = tomllib.loads(Path(__file__).with_suffix(".toml").read_text())
MODEL = "deepseek/" + SETTINGS["model"]

# A single model is shared by concurrent upstream puzzles. Retain usage from
# earlier attempts too, even when the harness discards their message history.
_requests: ContextVar[list[dict]] = ContextVar("requests")


def record_requests() -> list[dict]:
    requests = []
    _requests.set(requests)
    return requests


class ParityStream(OpenAIStreamedResponse):
    def _map_usage(self, response):
        # Unknown model aliases can yield zero usage in the pricing lookup.
        # Use the actual Chat Completions fields, including on the last chunk.
        usage = super()._map_usage(response)
        if response.model:
            _requests.get()[-1]["model"] = response.model
        if raw := response.usage:
            usage.input_tokens = raw.prompt_tokens
            usage.output_tokens = raw.completion_tokens
        return usage


class ParityModel(OpenAIChatModel):
    @property
    def _streamed_response_cls(self):
        return ParityStream

    @asynccontextmanager
    async def request_stream(self, *args, **kwargs):
        attempt = {}
        _requests.get().append(attempt)
        start = time.monotonic()
        try:
            async with super().request_stream(*args, **kwargs) as stream:
                try:
                    yield stream
                finally:
                    response = stream.get()
                    usage = response.usage
                    attempt.update(
                        finish_reason=(response.provider_details or {}).get(
                            "finish_reason", response.finish_reason
                        ),
                        input_tokens=usage.input_tokens,
                        output_tokens=usage.output_tokens,
                        reasoning_tokens=usage.details.get("reasoning_tokens"),
                    )
                if not (response.text or "").strip():
                    raise UnexpectedModelBehavior("Empty direct-ask reply")
        except Exception as exc:
            attempt["error"] = type(exc).__name__
            if status := getattr(exc, "status_code", None):
                attempt["status"] = status
            raise
        finally:
            attempt["latency_sec"] = time.monotonic() - start


def make_model() -> ParityModel:
    # Mock runs never use a real credential or an arbitrary alternate host.
    if port := os.environ.get("PPBENCH_MOCK_PORT"):
        endpoint = f"http://127.0.0.1:{int(port)}"
        key = "mock"
    else:
        endpoint = SETTINGS["endpoint"]
        key = os.environ["DEEPSEEK_API_KEY"]
    client = AsyncOpenAI(
        api_key=key,
        base_url=endpoint,
        max_retries=SETTINGS["sdk_retries"],
        timeout=SETTINGS["timeout_sec"],
    )
    return ParityModel(
        SETTINGS["model"],
        provider=OpenAIProvider(openai_client=client),
        settings=ModelSettings(
            timeout=SETTINGS["timeout_sec"],
            # Pydantic AI's max_tokens option sends max_completion_tokens.
            # DeepSeek uses the Chat Completions max_tokens field.
            extra_body={"max_tokens": SETTINGS["max_tokens"]},
        ),
    )


def summarize(requests: list[dict]) -> dict:
    last = requests[-1] if requests else {}
    reasoning = [
        r["reasoning_tokens"] for r in requests if r.get("reasoning_tokens") is not None
    ]
    return {
        "requests": requests,
        "model": last.get("model"),
        "finish_reason": last.get("finish_reason"),
        "latency_sec": sum(r["latency_sec"] for r in requests),
        "input_tokens": sum(r.get("input_tokens", 0) for r in requests),
        "output_tokens": sum(r.get("output_tokens", 0) for r in requests),
        "reasoning_tokens": sum(reasoning) if reasoning else None,
    }
