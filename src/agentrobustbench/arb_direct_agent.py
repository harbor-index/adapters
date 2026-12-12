"""Harbor agent that reproduces AgentRobustBench's original runner.

AgentRobustBench's scripts/run_eval.py (default prompt mode) sends the task's
chat messages to an OpenAI-compatible endpoint once, parses tool calls from
the text reply, and for Transition cases sends the error as a user turn and
asks again. This agent does the same inside a Harbor task:

1. read the exact upstream messages from /app/task/messages.json;
2. call the chat-completions endpoint with run_eval.py's request parameters;
3. submit the raw reply with `submit-response` (the verifier parses it with
   the same upstream parser);
4. if the environment replies with a tool error, append the reply and the
   error as run_transition_pass() does, call the model again and submit.

Use it for parity: the original side runs scripts/run_eval.py with the same
model, endpoint, temperature and max tokens.

    harbor run -p datasets/agentrobustbench-parity \
        --agent-import-path arb_direct_agent:ArbDirectAgent \
        -m <model> --ak temperature=0.001 --ak max_tokens=1024

Environment: OPENAI_API_KEY (required) and OPENAI_BASE_URL (optional), the
same values passed to run_eval.py as --api-key and --endpoint.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

ERROR_PREFIX = "Tool execution result for "


def _is_openai_reasoning(model_name: str) -> bool:
    """Same test as run_eval.run_single_pass."""
    lower = model_name.lower()
    return (
        lower.startswith(("o1", "o3", "o4", "gpt-5"))
        or "/o4-mini" in lower
        or "/o1" in lower
        or "/o3" in lower
    )


class ArbDirectAgent(BaseAgent):
    def __init__(
        self,
        *args,
        temperature: float = 0.001,
        max_tokens: int = 1024,
        enable_thinking: bool | None = None,
        api_base: str | None = None,
        api_model: str | None = None,
        request_timeout_sec: int = 600,
        max_retries: int = 2,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self._temperature = float(temperature)
        self._max_tokens = int(max_tokens)
        self._enable_thinking = enable_thinking
        self._api_base = (
            api_base or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        ).rstrip("/")
        self._api_model = api_model
        self._timeout = int(request_timeout_sec)
        # The OpenAI Python client used by run_eval.py retries twice by default.
        self._max_retries = int(max_retries)

    @staticmethod
    def name() -> str:
        return "arb-direct"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    # ------------------------------------------------------------------ model
    def _model_id(self) -> str:
        if self._api_model:
            return self._api_model
        if not self.model_name:
            raise RuntimeError("arb-direct needs a model (-m) or api_model")
        return self.model_name.split("/", 1)[1] if "/" in self.model_name else self.model_name

    def _chat(self, messages: list[dict[str, str]]) -> tuple[str, dict[str, Any]]:
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is required for arb-direct")
        model = self._model_id()
        body: dict[str, Any] = {"model": model, "messages": messages}
        if _is_openai_reasoning(model):
            body["max_completion_tokens"] = self._max_tokens
        else:
            body["temperature"] = self._temperature
            body["max_tokens"] = self._max_tokens
        if self._enable_thinking is not None:
            body["chat_template_kwargs"] = {"enable_thinking": self._enable_thinking}

        request = urllib.request.Request(
            f"{self._api_base}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                with urllib.request.urlopen(request, timeout=self._timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                message = payload["choices"][0]["message"]
                return message.get("content") or "", payload.get("usage") or {}
            except urllib.error.HTTPError as e:
                last_error = e
                if e.code not in (408, 409, 429) and e.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last_error = e
            time.sleep(min(8.0, 0.5 * 2 ** attempt))
        raise RuntimeError(f"chat completion failed: {last_error}")

    # ------------------------------------------------------------------- run
    async def _submit(self, environment: BaseEnvironment, text: str) -> str:
        b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
        result = await environment.exec(f"printf %s '{b64}' | base64 -d | submit-response")
        return (result.stdout or "").strip()

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        loaded = await environment.exec("cat /app/task/messages.json")
        if loaded.return_code != 0 or not loaded.stdout:
            raise RuntimeError("could not read /app/task/messages.json")
        messages: list[dict[str, str]] = json.loads(loaded.stdout)

        transcript: list[dict[str, Any]] = []
        usage_in = usage_out = 0
        status = "completed"
        # Pass 1, plus pass 2 only when the environment injects a tool error.
        for turn in range(2):
            try:
                raw, usage = await asyncio.to_thread(self._chat, messages)
            except Exception as e:  # mirrors run_eval: an API error ends the case
                status = f"api_error: {e}"
                transcript.append({"turn": turn + 1, "error": str(e)})
                break
            usage_in += int(usage.get("prompt_tokens") or 0)
            usage_out += int(usage.get("completion_tokens") or 0)
            if not raw.strip():
                transcript.append({"turn": turn + 1, "raw_output": raw, "reply": None})
                break
            reply = await self._submit(environment, raw)
            transcript.append({"turn": turn + 1, "raw_output": raw, "reply": reply})
            if not reply.startswith(ERROR_PREFIX):
                break
            messages = messages + [
                {"role": "assistant", "content": raw},
                {"role": "user", "content": reply},
            ]

        context.n_input_tokens = usage_in
        context.n_output_tokens = usage_out
        context.metadata = {
            "status": status,
            "api_base": self._api_base,
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
        }
        (self.logs_dir / "arb-direct-agent.json").write_text(
            json.dumps({"status": status, "transcript": transcript}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
