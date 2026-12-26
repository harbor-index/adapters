"""Harbor port of upstream's single model call, used for parity.

Upstream (MMStar eval/, a VLMEvalKit fork) runs no agent loop. For each question it
sends one chat completion and scores the raw text. This agent sends the same
request from the Harbor host:

- prompt: "Question: {question}\\n" (upstream.build_prompt, TSVDataset.build_prompt
  for an API model; the options are already inside `question`);
- image: decoded from the dataset and saved as JPEG (dump_image), then re-opened,
  thumbnailed to 512 px and JPEG-encoded again (OpenAIWrapper.prepare_inputs with
  encode_image_to_base64), sent with detail "low";
- payload: no system prompt, one user message [image, text], temperature 0,
  max_tokens 1024, n 1, POST {base_url}/chat/completions with a 60 s timeout;
- like BaseAPI.generate, a failed or empty answer is retried up to 5 times and then
  becomes upstream's fail message, which the scoring rule counts as wrong.
  Unlike upstream, a non-2xx reply is recorded as an error, and a trial whose API
  calls all failed raises ApiError (ApiRateLimitError for HTTP 429). Harbor then
  reports the trial as an error, leaves it out of the mean and reruns it on
  `harbor jobs resume`, instead of scoring an API failure as a wrong answer.

The original side runs upstream's eval/run.py in a fork that registers the GPT
wrapper (upstream's config.py lists only local models) and calls it with
[image_path, prompt]; see the README.

The completion is written to /app/response.txt for the verifier.
OPENAI_API_KEY (and optionally OPENAI_BASE_URL) must be set where Harbor runs.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import random
import tempfile
import time
from io import BytesIO
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.agents.installed.base import ApiError, ApiRateLimitError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from PIL import Image

from .upstream import IMG_DETAIL, IMG_SIZE, MAX_TOKENS, REQUEST_TIMEOUT_SEC, TEMPERATURE, UPSTREAM_COMMIT, build_prompt

TASK_DIR = "/app/task"
RESPONSE_PATH = "/app/response.txt"
DEFAULT_BASE_URL = "https://api.openai.com/v1"
FAIL_MSG = "Failed to obtain answer via API. "
EMPTY_ANSWER = "empty answer"
RETRY = 5
WAIT = 5


def _to_jpeg(image: Image.Image) -> bytes:
    if image.mode in ("RGBA", "P"):
        image = image.convert("RGB")
    buffered = BytesIO()
    image.save(buffered, format="JPEG")
    return buffered.getvalue()


def encode_image(data: bytes, target_size: int = IMG_SIZE) -> str:
    """dump_image, then encode_image_to_base64(target_size=512), as upstream."""
    dumped = _to_jpeg(Image.open(BytesIO(data)))
    image = Image.open(BytesIO(dumped))
    if image.mode in ("RGBA", "P"):
        image = image.convert("RGB")
    if target_size > 0:
        image.thumbnail((target_size, target_size))
    buffered = BytesIO()
    image.save(buffered, format="JPEG")
    return base64.b64encode(buffered.getvalue()).decode("utf-8")


def build_payload(model: str, prompt: str, image_b64: str, max_tokens: int = MAX_TOKENS) -> dict[str, Any]:
    content = [
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}", "detail": IMG_DETAIL}},
        {"type": "text", "text": prompt},
    ]
    return {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": max_tokens,
        "n": 1,
        "temperature": TEMPERATURE,
    }


def load_request_inputs(task_dir: Path) -> tuple[str, bytes]:
    record = json.loads((task_dir / "question.json").read_text())
    return build_prompt(record["question"]), (task_dir / record["image"]).read_bytes()


class HTTPStatusError(RuntimeError):
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}: {body[:500]}")
        self.status = status


def post_once(payload: dict[str, Any], base_url: str, api_key: str, timeout: int) -> tuple[str, dict[str, Any] | None]:
    import requests

    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    response = requests.post(f"{base_url}/chat/completions", headers=headers, data=json.dumps(payload), timeout=timeout * 1.1)
    if not 200 <= response.status_code < 300:
        # Upstream returns its fail message here and retries; raising keeps the
        # same retries but records why the call failed.
        raise HTTPStatusError(response.status_code, response.text)
    raw = response.json()
    return raw["choices"][0]["message"]["content"].strip(), raw


def generate(payload: dict[str, Any], base_url: str, api_key: str, timeout: int, wait: float = WAIT) -> tuple[str, dict[str, Any] | None, int, str | None]:
    """BaseAPI.generate: retry until a non-empty answer that is not the fail message."""
    answer, raw, error = None, None, None
    time.sleep(random.random() * 0.5)
    for attempt in range(1, RETRY + 1):
        try:
            answer, raw = post_once(payload, base_url, api_key, timeout)
            if answer and FAIL_MSG not in answer:
                return answer, raw, attempt, None
            error = EMPTY_ANSWER
        except Exception as e:  # upstream logs the error and retries
            error = str(e)
        time.sleep(random.random() * wait * 2)
    return (FAIL_MSG if answer in ("", None) else answer), raw, RETRY, error


def api_failure(error: str | None, attempts: int) -> ApiError:
    """The exception a trial raises when every try failed."""
    message = f"model API failed after {attempts} tries: {error}"
    if error and error.startswith("HTTP 429"):
        return ApiRateLimitError(message)
    return ApiError(message)


class MMStarParityAgent(BaseAgent):
    def __init__(self, *args, max_tokens: int = MAX_TOKENS, timeout_sec: int = REQUEST_TIMEOUT_SEC, **kwargs):
        super().__init__(*args, **kwargs)
        self._max_tokens = max_tokens
        self._timeout_sec = timeout_sec

    @staticmethod
    def name() -> str:
        return "mmstar-parity-agent"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        if not self.model_name:
            raise RuntimeError("model_name is required for MMStarParityAgent")
        model = self.model_name.split("/", 1)[1] if self.model_name.startswith("openai/") else self.model_name
        base_url = (os.environ.get("OPENAI_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        api_key = os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is not set where Harbor runs; the parity agent needs it")

        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "task"
            await environment.download_dir(TASK_DIR, task_dir)
            prompt, image = load_request_inputs(task_dir)
        payload = build_payload(model, prompt, encode_image(image), self._max_tokens)

        completion, raw, attempts, error = await asyncio.to_thread(generate, payload, base_url, api_key, self._timeout_sec)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "response.txt"
            path.write_text(completion)
            await environment.upload_file(path, RESPONSE_PATH)

        usage = (raw or {}).get("usage") or {}
        context.n_input_tokens = usage.get("prompt_tokens")
        context.n_output_tokens = usage.get("completion_tokens")
        context.metadata = {"model": model, "attempts": attempts, "error": error, "upstream_commit": UPSTREAM_COMMIT}
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "response.json").write_text(
            json.dumps(
                {
                    "prompt": prompt,
                    "response": completion,
                    "attempts": attempts,
                    "error": error,
                    "finish_reason": ((raw or {}).get("choices") or [{}])[0].get("finish_reason"),
                    "usage": usage,
                    "model": (raw or {}).get("model"),
                },
                indent=2,
            )
        )
        if FAIL_MSG in completion and error != EMPTY_ANSWER:
            # The API call itself failed (HTTP error, timeout, no connection).
            # Upstream would score this as a wrong answer. Raise so Harbor shows the
            # trial as an error and `harbor jobs resume` reruns it. Five empty
            # answers stay a wrong answer, as upstream, since a rerun would repeat them.
            raise api_failure(error, attempts)
