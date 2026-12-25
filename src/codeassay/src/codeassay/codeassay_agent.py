"""The CodeAssay agent for Harbor: one attempt and at most one repair.

This is a port of ``scripts/agents/openrouter_agent.py`` as ``scripts/ext/r3_run.py`` starts it, both in
CodeAssay 3.2.0. The system prompt, the task prompt, the repair prompt, the request parameters and the
rule that takes the program out of the reply are the ones of the upstream code.

The model is called from the machine that runs Harbor. The container only runs the public tests, so it
needs no network and never gets the API key.

Upstream restarts a task from scratch when a call fails at the provider or returns no program without
having reached the output limit. This agent raises ``ApiError`` in these cases. ``harbor run
--max-retries`` then does the restart. The parity configuration keeps the verifier result and the parity
check counts a final provider failure as zero.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import textwrap
import time
from datetime import UTC, datetime
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.agents.installed.base import ApiError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from openai import (
    AsyncOpenAI,
    AuthenticationError,
    NotFoundError,
    PermissionDeniedError,
)

from codeassay.adapter import STUB_SOLUTION, read_title_description

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

SYSTEM_PROMPT = (
    "You are a careful Python developer. "
    "Write a single self-contained Python module at `src/solution.py` that satisfies the tests. "
    "Only output code. Use standard library only."
)

TASK_PROMPT = """\
Task title: {title}

Task description:
{desc}

Unit test (excerpt):
{test_excerpt}

Implement the function(s) imported in the test from `src.solution`.
Return correct types. Avoid I/O and prints.
"""

EXCERPT_LINES = 80
PUBLIC_TEST_TIMEOUT_SEC = 60

# The output (stdout, then stderr, as upstream) goes to a file, because some environments add a line of
# their own to the output of a command that fails. `timeout` ends a run that hangs with exit code 137.
PUBLIC_TEST_OUTPUT = "/tmp/public_tests.txt"
PUBLIC_TEST_COMMAND = (
    f"PYTHONPATH=/app timeout -s KILL {PUBLIC_TEST_TIMEOUT_SEC} "
    "python -m pytest -q tests_public -x --maxfail=1 > /tmp/public.out 2> /tmp/public.err; "
    f"code=$?; cat /tmp/public.out /tmp/public.err > {PUBLIC_TEST_OUTPUT}; exit $code"
)


def build_prompt(task_yaml: Path, public_test: Path) -> str:
    title, desc = read_title_description(task_yaml)
    lines = public_test.read_text(encoding="utf-8").splitlines()
    return TASK_PROMPT.format(title=title, desc=desc, test_excerpt="\n".join(lines[:EXCERPT_LINES]))


def build_repair_prompt(prompt: str, test_output: str) -> str:
    failure = "\n".join(test_output.strip().splitlines()[-80:])[-1200:]
    # As upstream, dedent runs after the test output has been filled in. Pytest prints lines without
    # indentation, so the text usually keeps the four spaces at the start of its own lines.
    repair = textwrap.dedent(
        f"""\
    The code for this task failed the unit test below. FIX the entire module `src/solution.py`.
    Output ONLY the full corrected Python file.

    --- TRUNCATED TEST FAILURE ---
    {failure}
    --- END ---
    """
    )
    return prompt + "\n\n" + repair


def extract_code(text: str) -> str:
    """The first fenced block, or the whole reply when there is none."""
    m = re.search(r"```(?:python)?\n(.*?)```", text, re.DOTALL)
    return (m.group(1) if m else text).strip()


class CodeAssayAgent(BaseAgent):
    """Options are set with ``--agent-kwarg``. An option that is not set is not sent to the API."""

    def __init__(
        self,
        *args,
        provider_only: str | None = None,
        temperature: float | None = 0.0,
        top_p: float | None = None,
        seed: int | None = None,
        reasoning: str | None = None,
        max_output_tokens: int = 16384,
        request_timeout_sec: float = 300,
        **kwargs,
    ):
        """
        Args:
            provider_only: The OpenRouter endpoints to allow, separated by commas (e.g. ``deepinfra/fp8``).
            reasoning: ``off``, ``on`` or a reasoning effort such as ``low``.
            request_timeout_sec: The time limit for one API request.
        """
        super().__init__(*args, **kwargs)
        self._timeout = request_timeout_sec
        sampling = {"temperature": temperature, "top_p": top_p, "seed": seed}
        provider = {"allow_fallbacks": False, "require_parameters": True}
        if provider_only:
            provider["only"] = [p.strip() for p in provider_only.split(",")]
        extra_body: dict = {"provider": provider}
        # An unquoted "off" or "on" arrives as a boolean when the options come from a YAML file.
        if reasoning in ("off", False):
            extra_body["reasoning"] = {"enabled": False}
        elif reasoning in ("on", True):
            extra_body["reasoning"] = {"enabled": True}
        elif reasoning:
            extra_body["reasoning"] = {"effort": reasoning}
        self._request = {
            "model": (self.model_name or "").removeprefix("openrouter/"),
            "max_tokens": max_output_tokens,
            **{k: v for k, v in sampling.items() if v is not None},
            "extra_body": extra_body,
        }

    @staticmethod
    def name() -> str:
        return "codeassay-agent"

    def version(self) -> str:
        return "3.2.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        if not self._request["model"]:
            raise ValueError("codeassay-agent needs a model, e.g. -m deepseek/deepseek-v4-flash-0731")
        if not self._get_env("OPENROUTER_API_KEY"):
            raise ValueError("OPENROUTER_API_KEY is not set")

    def _log(self, event: str, **fields) -> None:
        now = datetime.now(UTC).isoformat(timespec="milliseconds")
        with open(self.logs_dir / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": now, "event": event, **fields}, ensure_ascii=False) + "\n")

    async def _generate(self, client: AsyncOpenAI, prompt: str, attempt: int, context: AgentContext) -> tuple[str, bool]:
        """The program of one reply, and whether the reply stopped at the output limit."""
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}]
        (self.logs_dir / f"attempt{attempt}_prompt.txt").write_text(prompt, encoding="utf-8")
        start = time.monotonic()
        try:
            reply = await client.chat.completions.create(messages=messages, timeout=self._timeout, **self._request)
        except Exception as exc:
            self._log("api_error", attempt=attempt, error=f"{type(exc).__name__}: {exc}"[:2000])
            if isinstance(exc, (AuthenticationError, NotFoundError, PermissionDeniedError)):
                raise  # a wrong key or model name, which a retry does not fix
            raise ApiError(f"attempt {attempt}: {type(exc).__name__}: {exc}") from exc

        text = (reply.choices[0].message.content or "") if reply.choices else ""
        finish_reason = reply.choices[0].finish_reason if reply.choices else None
        (self.logs_dir / f"attempt{attempt}_reply.txt").write_text(text, encoding="utf-8")
        # `provider` and `cost` are fields of OpenRouter that the SDK passes through.
        dumped = reply.model_dump()
        usage = dumped.get("usage") or {}
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        context.n_input_tokens = (context.n_input_tokens or 0) + (usage.get("prompt_tokens") or 0)
        context.n_output_tokens = (context.n_output_tokens or 0) + (usage.get("completion_tokens") or 0)
        context.n_cache_tokens = (context.n_cache_tokens or 0) + (cached or 0)
        if usage.get("cost") is not None:
            context.cost_usd = (context.cost_usd or 0) + usage["cost"]
        code = extract_code(text)
        self._log(
            "api_call",
            attempt=attempt,
            request=self._request,
            wall_sec=round(time.monotonic() - start, 3),
            response_id=reply.id,
            served_model=reply.model,
            serving_provider=dumped.get("provider"),
            finish_reason=finish_reason,
            usage=usage,
            empty_code=not code,
        )
        return code, finish_reason == "length"

    async def _write_solution(self, environment: BaseEnvironment, code: str, name: str) -> None:
        path = self.logs_dir / name
        path.write_text(code, encoding="utf-8")
        await environment.upload_file(path, "/app/src/solution.py")

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        # `instruction` is written for standard agents. This agent builds the upstream prompt instead.
        with tempfile.TemporaryDirectory() as tmp:
            task_yaml, public_test = Path(tmp) / "task.yaml", Path(tmp) / "test_solution.py"
            await environment.download_file("/app/task.yaml", task_yaml)
            await environment.download_file("/app/tests_public/test_solution.py", public_test)
            prompt = build_prompt(task_yaml, public_test)

        base_url = os.environ.get("OPENROUTER_BASE_URL", OPENROUTER_BASE_URL)
        async with AsyncOpenAI(api_key=self._get_env("OPENROUTER_API_KEY"), base_url=base_url) as client:
            code, truncated = await self._generate(client, prompt, 1, context)
            if not code:
                if not truncated:
                    raise ApiError("attempt 1: the reply holds no program")
                # The model used up its output tokens. Upstream counts this as a wrong program.
                self._log("no_program", attempt=1)
                await self._write_solution(environment, STUB_SOLUTION, "attempt1.py")
                return
            await self._write_solution(environment, code + "\n", "attempt1.py")

            result = await environment.exec(PUBLIC_TEST_COMMAND, cwd="/app")
            passed = result.return_code == 0
            self._log("public_tests", attempt=1, passed=passed, exit_code=result.return_code)
            if passed:
                return
            if result.return_code == 137:
                output = "[TIMEOUT: test execution exceeded limit]"
            else:
                output_file = self.logs_dir / "public_tests.txt"
                await environment.download_file(PUBLIC_TEST_OUTPUT, output_file)
                output = output_file.read_text(encoding="utf-8", errors="replace")

            code, _ = await self._generate(client, build_repair_prompt(prompt, output), 2, context)
            if code:
                await self._write_solution(environment, code + "\n", "attempt2.py")
