"""Harbor agent that answers each task with the official harness's request.

It reads the image paths and the official prompt back from the task
instruction, downloads the images from the task environment, sends the same
chat-completions request as the official VLMEvalKit harness (up to 10
attempts, as there), and writes the answer where the verifier reads it.

When no attempt gives an answer, the harness records its fail message for the
question; this agent ends the trial with a Harbor API error instead, which has
no valid reward. Both count as a failed call, never as a wrong answer.

Options (harbor run --ak key=value), as GPT4V's arguments in the harness:
max_tokens (default 2048) and timeout (default 60 s, sent as 1.1 times that).

Harbor loads it in its own process, so run Harbor with Pillow installed and
this package's src/ directory on PYTHONPATH. The agent reads OPENAI_API_KEY,
and OPENAI_BASE_URL for an OpenAI-compatible endpoint, from Harbor's agent env
(--agent-env, or env in a job config's agent entry) or else the environment.
"""

import asyncio
import hashlib
import json
import random
import tempfile
import time
from pathlib import Path

import openai
from harbor.agents.base import BaseAgent
from harbor.agents.computer_1.runtime import RuntimeRequestError
from harbor.agents.installed.base import AgentAuthenticationError, ModelNotFoundError, UnknownApiError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from .official_request import (
    DEFAULT_TIMEOUT,
    MAX_TOKENS,
    RETRY,
    WAIT,
    build_payload,
    image_url,
    is_success,
    request_timeout,
)
from .prompt import parse_instruction

ANSWER_PATH = "/logs/artifacts/answer.txt"


class NoAnswerError(Exception):
    """No attempt gave an answer: the harness records its fail message here."""

    def __init__(self, last_response: object | None, last_error: Exception | None):
        self.last_response, self.last_error = last_response, last_error
        super().__init__(f"No answer after {RETRY} attempts; last attempt: {self.reason}")

    @property
    def reason(self) -> str:
        exc = self.last_error
        if exc is None:
            choices = getattr(self.last_response, "choices", None) or [None]
            finish = getattr(choices[0], "finish_reason", None)
            return "empty reply" + (f" (finish_reason {finish})" if finish else "")
        details = [str(d) for d in (getattr(exc, "status_code", None), getattr(exc, "code", None)) if d]
        return type(exc).__name__ + (f" ({', '.join(details)})" if details else "")


def complete_with_retry(client, payload: dict, sleep=time.sleep, rand=random.random) -> tuple[str, object, int]:
    """Retry like BaseAPI.generate (vlmeval/api/base.py lines 244-266).

    Returns (answer, response, attempts), or raises NoAnswerError where the
    harness would return its fail message. Upstream also waits up to 0.5 s
    before the first attempt; that only spreads load and is left out.
    """
    last_resp, last_exc = None, None
    for attempt in range(RETRY):
        try:
            resp = client.chat.completions.create(**payload)
            last_resp, last_exc = resp, None
            content = resp.choices[0].message.content
            answer = content.strip() if isinstance(content, str) else None
            if is_success(answer):
                return answer, resp, attempt + 1
        except Exception as exc:  # noqa: BLE001 - upstream retries on any failure
            last_exc = exc
        if attempt + 1 < RETRY:
            sleep(rand() * WAIT * 2)
    raise NoAnswerError(last_resp, last_exc)


class MMSIParityAgent(BaseAgent):
    def __init__(self, *args, max_tokens: int = MAX_TOKENS, timeout: float = DEFAULT_TIMEOUT, **kwargs):
        super().__init__(*args, **kwargs)
        if int(max_tokens) < 1 or float(timeout) <= 0:
            raise ValueError("max_tokens and timeout must be positive")
        self.max_tokens, self.timeout = int(max_tokens), timeout

    @staticmethod
    def name() -> str:
        return "mmsi-bench-vlmevalkit"

    def version(self) -> str:
        return "1.1.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        # Nothing is installed in the task container; the request is sent from the host.
        pass

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        if not self.model_name or not self.model_name.strip():
            raise ModelNotFoundError("Specify the model with -m, for example gpt-4.1-2025-04-14")
        paths, prompt = parse_instruction(instruction)
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp)
            raws = []
            for i, path in enumerate(paths):
                local = workdir / f"download-{i}"
                try:
                    await environment.download_file(path, local)
                    raws.append(local.read_bytes())
                except Exception as exc:  # noqa: BLE001 - download errors vary by backend
                    raise RuntimeRequestError("download image", 0, type(exc).__name__) from None
            urls = await asyncio.to_thread(
                lambda: [image_url(raw, workdir, str(i)) for i, raw in enumerate(raws)]
            )
        payload = build_payload(self.model_name, urls, prompt, max_tokens=self.max_tokens)
        try:
            # Harbor's agent env (--agent-env, a job's agent env) first, then the process env.
            client = openai.OpenAI(
                api_key=self._get_env("OPENAI_API_KEY"),
                base_url=self._get_env("OPENAI_BASE_URL"),
                timeout=request_timeout(self.timeout),
                max_retries=0,
            )
        except openai.OpenAIError as exc:
            # Harbor excludes this pre-inference failure from grading and metrics.
            raise AgentAuthenticationError(str(exc)) from None
        try:
            answer, resp, attempts = await asyncio.to_thread(complete_with_retry, client, payload)
        except NoAnswerError as exc:
            # Timeouts, filters, API errors and empty replies alike: Harbor gives
            # UnknownApiError no valid reward, as the parity rule needs.
            raise UnknownApiError(str(exc)) from None
        finally:
            client.close()

        data = answer.encode("utf-8", errors="surrogatepass")
        usage = getattr(resp, "usage", None)
        choices = getattr(resp, "choices", None) or [None]
        context.n_input_tokens = getattr(usage, "prompt_tokens", None)
        context.n_output_tokens = getattr(usage, "completion_tokens", None)
        context.metadata = {
            "attempts": attempts,
            "max_tokens": self.max_tokens,
            "timeout": self.timeout,
            "served_model": getattr(resp, "model", None),
            "finish_reason": getattr(choices[0], "finish_reason", None),
            "payload_sha256": hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest(),
            "answer_sha256": hashlib.sha256(data).hexdigest(),
        }
        response = self.logs_dir / "answer.txt"
        try:
            response.write_bytes(data)
            await environment.upload_file(response, ANSWER_PATH)
        except Exception as exc:  # noqa: BLE001 - upload errors vary by backend
            raise RuntimeRequestError("deliver answer", 0, type(exc).__name__) from None
