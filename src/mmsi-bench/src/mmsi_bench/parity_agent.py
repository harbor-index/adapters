"""Harbor agent that answers each task with the official harness's request.

It reads the image paths and the official prompt back from the task
instruction, downloads the images from the task environment, sends the same
chat-completions request as the official VLMEvalKit harness (up to 10
attempts, as there), and writes the answer where the verifier reads it.

Harbor loads it in its own process, so run Harbor with Pillow installed and
this package's src/ directory on PYTHONPATH. The OpenAI client reads
OPENAI_API_KEY, and OPENAI_BASE_URL for an OpenAI-compatible endpoint.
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
from harbor.agents.installed.base import (
    AgentAuthenticationError,
    AgentSafetyRefusalError,
    ApiUsageLimitError,
    ModelNotFoundError,
    UnknownApiError,
)
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.error_policy import ERROR_POLICIES
from harbor.trial.errors import AgentTimeoutError

from .official_request import RETRY, TIMEOUT, WAIT, build_payload, image_url, is_success
from .prompt import parse_instruction

ANSWER_PATH = "/logs/artifacts/answer.txt"


def complete_with_retry(client, payload: dict, sleep=time.sleep, rand=random.random) -> tuple[str, object | None, int]:
    """Retry like BaseAPI.generate (vlmeval/api/base.py lines 244-266).

    Returns (answer, last response, attempts). Upstream also waits up to 0.5 s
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
    if last_exc is not None:
        raise last_exc
    # Upstream answers with its fail message, which scores 0; so does an empty answer.
    return "", last_resp, RETRY


class MMSIParityAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "mmsi-bench-vlmevalkit"

    def version(self) -> str:
        return "1.0.0"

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
        payload = build_payload(self.model_name, urls, prompt)
        try:
            client = openai.OpenAI(timeout=TIMEOUT, max_retries=0)
        except openai.OpenAIError as exc:
            # Harbor excludes this pre-inference failure from grading and metrics.
            raise AgentAuthenticationError(str(exc)) from None
        try:
            answer, resp, attempts = await asyncio.to_thread(complete_with_retry, client, payload)
        except openai.APITimeoutError:
            raise AgentTimeoutError(f"Request timed out on all {RETRY} attempts") from None
        except openai.OpenAIError as exc:
            if getattr(exc, "status_code", None) == 402:
                raise ApiUsageLimitError("Provider credit limit reached") from None
            if isinstance(exc, openai.ContentFilterFinishReasonError) or getattr(exc, "code", None) in (
                "content_filter",
                "content_policy_violation",
            ):
                raise AgentSafetyRefusalError("Provider filtered the request") from None
            # Harbor looks up exact exception names, not their parent classes.
            if type(exc).__name__ in ERROR_POLICIES:
                raise
            raise UnknownApiError(f"Completion failed ({type(exc).__name__})") from None
        except Exception as exc:  # noqa: BLE001 - e.g. a malformed response on every attempt
            raise UnknownApiError(f"Completion failed ({type(exc).__name__})") from None
        finally:
            client.close()

        data = answer.encode("utf-8", errors="surrogatepass")
        usage = getattr(resp, "usage", None)
        choices = getattr(resp, "choices", None) or [None]
        context.n_input_tokens = getattr(usage, "prompt_tokens", None)
        context.n_output_tokens = getattr(usage, "completion_tokens", None)
        context.metadata = {
            "attempts": attempts,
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
