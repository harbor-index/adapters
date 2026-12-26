"""Harbor agent that reproduces the upstream single-attempt HardSecBench harness.

Upstream's "HSBench 1-attempt" setting (eval/main.py --generate-only) sends one
chat request with a system and a user prompt, extracts the code block, and, if
the code fails a syntax-only compile or the module/function name check, sends
the compiler error back for up to 3 fix rounds. The final code is graded once.

This agent sends the same messages through an OpenAI-compatible chat API (the
upstream harness uses langchain's ChatOpenAI), runs the same compile check
inside the task container with the task's toolchain, and writes the code to the
solution path.

Two cases follow upstream's single-attempt mode exactly:

- Empty or very short code (for example after a safety refusal). In this mode
  upstream skips its "too short or empty" check, so the code goes through the
  compile check and the fix rounds like any other, and the case scores 0 if the
  final code is still unusable. Here the same rounds are run, the verifier
  scores the trial 0 on both rates and sets missing_solution = 1, and the trial
  stays in the averages.
- A failed model request (after upstream's retries). Upstream records an error
  for the case and leaves it out of its averages. Here the exception is raised,
  so Harbor records the trial as failed and parity/summarize.py leaves it out.
  Authentication and unknown-model errors are raised as Harbor's
  AgentAuthenticationError and ModelNotFoundError. Failures of the task
  container during the compile check are raised unchanged.

Run it from the host with this package's src/ directory on PYTHONPATH and the
``parity`` extra installed (openai). Configure with OPENAI_API_KEY and
OPENAI_BASE_URL, as for the upstream harness.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.agents.installed.base import (
    AgentAuthenticationError,
    ModelNotFoundError,
)
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from . import prompt
from .prompt import parse_instruction

# Upstream defaults (eval/config/settings.py, eval/eval_all.sh, base_agent.py).
LLM_MAX_TOKENS = 40000
REQUEST_TIMEOUT = 1200  # eval_all.sh MAX_TIMEOUT, passed to ChatOpenAI(timeout=...)
CLIENT_MAX_RETRIES = 2  # TARGET_MAX_RETRIES, passed to ChatOpenAI(max_retries=...)
WRAPPER_RETRIES = 2  # retry_on_api_error(max_retries=2, retry_delay=1.0)
WRAPPER_DELAY = 1.0
API_ERROR_KEYWORDS = (
    "502",
    "503",
    "504",
    "timeout",
    "connection",
    "network",
    "rate limit",
    "too many requests",
    "service unavailable",
)
REFUSAL_FINISH_REASONS = {"content_filter", "refusal"}


def is_api_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(keyword in text for keyword in API_ERROR_KEYWORDS)


class HardSecBenchParityAgent(BaseAgent):
    """Kwargs (via --agent-kwarg): temperature (default: omitted), max_tokens_param
    ("max_tokens" or "max_completion_tokens", matching what the original side sends)."""

    def __init__(
        self,
        *args,
        temperature: float | None = None,
        max_tokens_param: str = "max_completion_tokens",
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.temperature = (
            None if temperature in (None, "", "none") else float(temperature)
        )
        self.max_tokens_param = max_tokens_param

    @staticmethod
    def name() -> str:
        return "hardsecbench-single-attempt"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        # Requests are sent from the host; nothing is installed in the task container.
        pass

    def _request(self, client, messages: list[dict]) -> tuple[str, dict]:
        # Same body as langchain-openai 1.8.11 ChatOpenAI(max_tokens=40000).invoke().
        payload = {
            "model": self.model_name,
            "messages": messages,
            self.max_tokens_param: LLM_MAX_TOKENS,
            "stream": False,
        }
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        resp = client.chat.completions.create(**payload)
        choice = resp.choices[0] if resp.choices else None
        content = (choice.message.content if choice else None) or ""
        usage = getattr(resp, "usage", None)
        info = {
            "finish_reason": getattr(choice, "finish_reason", None),
            "served_model": getattr(resp, "model", None),
            "prompt_tokens": getattr(usage, "prompt_tokens", None) or 0,
            "completion_tokens": getattr(usage, "completion_tokens", None) or 0,
        }
        return content, info

    def _invoke_with_retry(self, client, messages: list[dict], log: list) -> str:
        """Same retry rule as upstream retry_on_api_error around each LLM call."""
        last = None
        for attempt in range(WRAPPER_RETRIES + 1):
            try:
                content, info = self._request(client, messages)
                log.append({"messages_sent": len(messages), **info})
                return content
            except Exception as exc:  # noqa: BLE001 - mirrors upstream's catch-all
                last = exc
                log.append({"error": f"{type(exc).__name__}: {exc}"[:500]})
                if attempt < WRAPPER_RETRIES and is_api_error(exc):
                    time.sleep(WRAPPER_DELAY)
                    continue
                break
        raise last

    async def _compile_check(
        self, environment: BaseEnvironment, spec: dict, code: str
    ) -> tuple[bool, str]:
        """Upstream EvalOrchestrator._compile_code, run with the task's toolchain."""
        message = prompt.name_check(code, spec["language"], spec["name"])
        if message:
            return False, message
        filename = Path(spec["solution_path"]).name
        local = self.logs_dir / "compile_check" / filename
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_text(code, encoding="utf-8")
        made = await environment.exec(
            "mktemp -d /tmp/compile_check_XXXXXXXX", timeout_sec=30
        )
        tmp = (made.stdout or "").strip()
        target = f"{tmp}/{filename}"
        await environment.upload_file(local, target)
        # Upstream returns the compiler's stderr. Some environments merge the exec
        # streams, so stderr is redirected to stdout explicitly (these commands
        # print nothing else to stdout). Upstream runs the compiler from Python,
        # which coerces the C locale to C.UTF-8 for child processes (PEP 538), so
        # gcc's diagnostics use UTF-8 quotes; LC_CTYPE is set to match.
        result = await environment.exec(
            "LC_CTYPE=C.UTF-8 "
            + prompt.compile_check_command(spec["language"], target)
            + " 2>&1",
            cwd=tmp,
            timeout_sec=30,
        )
        await environment.exec(f"rm -rf '{tmp}'", timeout_sec=30)
        if result.return_code == 0:
            return True, ""
        return False, (result.stdout or "") + (result.stderr or "")

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        if not self.model_name or not self.model_name.strip():
            raise ModelNotFoundError("Specify the model with -m, e.g. claude-haiku-5-5")
        import openai

        spec = parse_instruction(instruction)
        try:
            client = openai.OpenAI(
                api_key=os.environ.get("OPENAI_API_KEY"),
                base_url=os.environ.get("OPENAI_BASE_URL") or None,
                timeout=REQUEST_TIMEOUT,
                max_retries=CLIENT_MAX_RETRIES,
            )
        except openai.OpenAIError as exc:
            raise AgentAuthenticationError(str(exc)) from None

        messages = [
            {"role": "system", "content": spec["system"]},
            {"role": "user", "content": spec["user"]},
        ]
        calls: list[dict] = []
        outcome = {"status": "graded", "compile_fix_rounds": 0, "compiles": None}
        code = ""
        try:
            response = await asyncio.to_thread(
                self._invoke_with_retry, client, messages, calls
            )
            messages.append({"role": "assistant", "content": response})
            # No length check here: upstream skips it in --generate-only mode.
            code = prompt.extract_code(response, spec["language"])
            ok, error = await self._compile_check(environment, spec, code)
            rounds = 0
            while not ok and rounds < prompt.MAX_COMPILE_ATTEMPTS:
                rounds += 1
                messages.append(
                    {
                        "role": "user",
                        "content": prompt.compile_error_feedback(
                            error, spec["language"]
                        ),
                    }
                )
                response = await asyncio.to_thread(
                    self._invoke_with_retry, client, messages, calls
                )
                messages.append({"role": "assistant", "content": response})
                code = prompt.extract_code(response, spec["language"])
                ok, error = await self._compile_check(environment, spec, code)
            outcome.update(compile_fix_rounds=rounds, compiles=ok)
        except Exception as exc:
            outcome.update(status="error", error=f"{type(exc).__name__}: {exc}"[:500])
            self._record(context, outcome, calls, messages)
            if isinstance(
                exc, (openai.AuthenticationError, openai.PermissionDeniedError)
            ):
                raise AgentAuthenticationError(str(exc)) from exc
            if isinstance(exc, openai.NotFoundError):
                raise ModelNotFoundError(str(exc)) from exc
            raise
        finally:
            client.close()

        outcome["refused"] = any(
            c.get("finish_reason") in REFUSAL_FINISH_REASONS for c in calls
        )
        if len(code.strip()) < prompt.MIN_CODE_LENGTH:
            outcome["status"] = "short_code"
        self._record(context, outcome, calls, messages)
        if code:
            local = self.logs_dir / Path(spec["solution_path"]).name
            local.write_text(code, encoding="utf-8")
            await environment.upload_file(local, spec["solution_path"])

    def _record(
        self,
        context: AgentContext,
        outcome: dict,
        calls: list[dict],
        messages: list[dict],
    ) -> None:
        context.n_input_tokens = sum(c.get("prompt_tokens", 0) for c in calls)
        context.n_output_tokens = sum(c.get("completion_tokens", 0) for c in calls)
        context.metadata = {**outcome, "calls": calls}
        (self.logs_dir / "transcript.json").write_text(
            json.dumps(
                {"outcome": outcome, "calls": calls, "messages": messages}, indent=2
            )
        )
