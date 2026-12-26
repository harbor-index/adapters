"""Harbor port of upstream's single model call, used for parity.

Upstream (mmmu-pro/infer/infer_gpt.py) runs no agent loop. For each question it
sends one chat completion and scores the raw text. This agent sends the same
request from the Harbor host:

- prompt: rebuilt from /app/task/question.json with upstream's own functions
  (upstream.build_prompt), CoT prompts by default;
- images: in upstream's order, each re-encoded as PNG base64 with the
  "data:image/jpeg;base64," label, as encode_pil_image / make_interleave_content do;
- payload: upstream's system prompt, one user message [text, *images],
  max_tokens 4096, no temperature (API default), POST {base_url}/chat/completions
  with `requests` and a 60 s timeout; network errors are retried as in the fork;
- any failure (HTTP error, missing "choices", timeout) gives the response "",
  which is what upstream's evaluate.py scores for its {"error": ...} responses.

The completion is written to /app/response.txt for the verifier.
OPENAI_API_KEY (and optionally OPENAI_BASE_URL) must be set where Harbor runs.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from PIL import Image

from .upstream import MAX_TOKENS, REQUEST_TIMEOUT_SEC, SYSTEM_PROMPT, UPSTREAM_COMMIT, build_prompt

TASK_DIR = "/app/task"
RESPONSE_PATH = "/app/response.txt"
DEFAULT_BASE_URL = "https://api.openai.com/v1"


def encode_pil_image(pil_image: Image.Image) -> str:
    buffered = BytesIO()
    pil_image.save(buffered, format="PNG")
    return base64.b64encode(buffered.getvalue()).decode("utf-8")


def build_payload(model: str, prompt: str, images: list[Image.Image], max_tokens: int = MAX_TOKENS) -> dict[str, Any]:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for image in images:
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encode_pil_image(image)}"}})
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ],
        "max_tokens": max_tokens,
    }


def load_request_inputs(task_dir: Path, mode: str) -> tuple[str, list[Image.Image]]:
    record = json.loads((task_dir / "question.json").read_text())
    prompt, order = build_prompt(record, mode)
    files = {int(n): name for n, name in record["images"].items()}
    images = []
    for n in order:
        image = Image.open(task_dir / "images" / files[n])
        image.load()
        images.append(image)
    return prompt, images


def post(payload: dict[str, Any], base_url: str, api_key: str, timeout: int) -> dict[str, Any]:
    import requests

    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    # Same as the parity fork: retry only network errors where no response arrived.
    for attempt in range(3):
        try:
            response = requests.post(f"{base_url}/chat/completions", headers=headers, json=payload, timeout=timeout)
            break
        except requests.exceptions.ConnectionError:
            if attempt == 2:
                raise
    return response.json()


class MMMUProParityAgent(BaseAgent):
    def __init__(self, *args, mode: str = "cot", max_tokens: int = MAX_TOKENS, timeout_sec: int = REQUEST_TIMEOUT_SEC, **kwargs):
        super().__init__(*args, **kwargs)
        self._mode = mode
        self._max_tokens = max_tokens
        self._timeout_sec = timeout_sec

    @staticmethod
    def name() -> str:
        return "mmmu-pro-parity-agent"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        if not self.model_name:
            raise RuntimeError("model_name is required for MMMUProParityAgent")
        model = self.model_name.split("/", 1)[1] if self.model_name.startswith("openai/") else self.model_name
        base_url = os.environ.get("OPENAI_BASE_URL") or DEFAULT_BASE_URL
        api_key = os.environ.get("OPENAI_API_KEY", "")

        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / "task"
            await environment.download_dir(TASK_DIR, task_dir)
            prompt, images = load_request_inputs(task_dir, self._mode)
        payload = build_payload(model, prompt, images, self._max_tokens)

        raw: dict[str, Any] | None = None
        error = None
        try:
            raw = await asyncio.to_thread(post, payload, base_url, api_key, self._timeout_sec)
            completion = raw["choices"][0]["message"]["content"] or ""
        except Exception as e:  # upstream: response = {"error": str(e)}, scored as ""
            completion = ""
            error = str(e)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "response.txt"
            path.write_text(completion)
            await environment.upload_file(path, RESPONSE_PATH)

        usage = (raw or {}).get("usage") or {}
        context.n_input_tokens = usage.get("prompt_tokens")
        context.n_output_tokens = usage.get("completion_tokens")
        context.metadata = {"model": model, "mode": self._mode, "error": error, "upstream_commit": UPSTREAM_COMMIT}
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "response.json").write_text(
            json.dumps(
                {
                    "prompt": prompt,
                    "num_images": len(images),
                    "response": completion,
                    "error": error,
                    "finish_reason": ((raw or {}).get("choices") or [{}])[0].get("finish_reason"),
                    "usage": usage,
                    "model": (raw or {}).get("model"),
                },
                indent=2,
            )
        )
