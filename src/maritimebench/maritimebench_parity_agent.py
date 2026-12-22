"""Harbor-side reimplementation of the OpenCompass API evaluation, for parity.

Upstream evaluates MaritimeBench with OpenCompass: one chat completion per
question through its ``OpenAISDK`` model, a single user message holding the
rendered prompt, ``max_tokens=max_out_len``, ``n=1`` and the model's
``temperature`` (unset, so the API default) and the model's ``extra_body``. The
reply is then parsed with ``parse_bracketed_answer``. OpenCompass treats a reply
with empty content as a failed call: it retries and, if every attempt is empty,
raises. This agent does the same, so such a question ends as an error, not a 0.

Parity sets ``extra_body={"thinking": {"type": "disabled"}}`` on both sides
(``--ak thinking=disabled``, the default here): with adaptive thinking on,
claude-haiku-5-5 sometimes spends all of ``max_out_len`` thinking and returns
no text.

This agent makes the same request for a Harbor task. It recovers the upstream
prompt from ``instruction.md`` and writes the raw reply to ``/app/answer.txt``,
which the task's verifier parses with the same function.

Run with (from the adapters repository root):

    PYTHONPATH="$PWD/src/maritimebench:$PWD/src/maritimebench/src" harbor run \
        -p datasets/maritimebench \
        --agent maritimebench_parity_agent:MaritimeBenchLLMAgent \
        -m anthropic/claude-haiku-5-5 \
        --ak api_base=https://api.anthropic.com/v1/ --ak api_key_env=ANTHROPIC_API_KEY \
        --ak thinking=disabled

Requires ``openai`` in Harbor's environment. The API key is read from the
environment variable named by ``api_key_env`` (default ``OPENAI_API_KEY``).
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from openai import OpenAI

from maritimebench.adapter import parse_instruction

ANSWER_PATH = "/app/answer.txt"
# max_out_len of the original side's model config (parity/eval_maritimebench.py).
MAX_OUT_LEN = 1024


class MaritimeBenchLLMAgent(BaseAgent):
    """Single chat-completion call, mirroring OpenCompass ``OpenAISDK``."""

    @staticmethod
    def name() -> str:
        return "maritimebench-llm"

    def version(self) -> str:
        return "1.0.0"

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        *,
        api_base: str | None = None,
        api_key_env: str = "OPENAI_API_KEY",
        max_out_len: int = MAX_OUT_LEN,
        retry: int = 4,
        thinking: str | None = "disabled",
        **kwargs,
    ):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        if not model_name:
            raise ValueError("model_name is required for MaritimeBenchLLMAgent")
        self._api_base = api_base or os.environ.get("OPENAI_BASE_URL")
        self._api_key_env = api_key_env
        self._max_out_len = int(max_out_len)
        self._retry = int(retry)
        # OpenCompass passes its model's extra_body through unchanged.
        self._extra_body = (
            {"thinking": {"type": thinking}}
            if thinking and thinking.lower() != "none"
            else None
        )

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    def _model_id(self) -> str:
        # Harbor model names may carry a provider prefix ("anthropic/...");
        # the OpenAI-compatible endpoint takes the bare id.
        return (
            self.model_name.split("/", 1)[1]
            if "/" in self.model_name
            else self.model_name
        )

    def _complete(self, prompt: str) -> dict:
        client = OpenAI(
            api_key=os.environ[self._api_key_env],
            base_url=self._api_base,
            max_retries=self._retry,
        )
        last = None
        for _ in range(self._retry):
            response = client.chat.completions.create(
                model=self._model_id(),
                max_tokens=self._max_out_len,
                n=1,
                temperature=None,
                messages=[{"role": "user", "content": prompt}],
                extra_body=self._extra_body,
            )
            last = response.model_dump()
            if last["choices"][0]["message"]["content"]:
                return last
        finish = last["choices"][0].get("finish_reason") if last else None
        raise RuntimeError(
            f"empty reply after {self._retry} attempts (finish_reason={finish!r})"
        )

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        prompt = parse_instruction(instruction)
        body = await asyncio.to_thread(self._complete, prompt)
        content = body["choices"][0]["message"]["content"]

        with tempfile.TemporaryDirectory() as tmp:
            answer = Path(tmp) / "answer.txt"
            answer.write_text(content, encoding="utf-8")
            await environment.upload_file(answer, ANSWER_PATH)

        usage = body.get("usage") or {}
        context.n_input_tokens = usage.get("prompt_tokens")
        context.n_output_tokens = usage.get("completion_tokens")
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "response.json").write_text(
            json.dumps(
                {
                    "model": body.get("model"),
                    "finish_reason": body["choices"][0].get("finish_reason"),
                    "extra_body": self._extra_body,
                    "usage": usage,
                    "prompt": prompt,
                    "content": content,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
