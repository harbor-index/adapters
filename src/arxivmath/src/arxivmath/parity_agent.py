"""Single-call LLM Harbor agent matching eth-sri/matharena PureModelSolver for Scenario 3 parity."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.options import AgentOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from pydantic import Field

from arxivmath.constants import ARTIFACT_INSTRUCTION
from arxivmath.parity_client import call_single_completion

DEFAULT_MAX_COMPLETION_TOKENS = 16384
DEFAULT_TIMEOUT_SEC = 180.0


class ArxivMathSingleCallOptions(AgentOptions):
    """Validated user-facing options for ArxivMathSingleCallAgent."""

    max_completion_tokens: int | None = Field(
        default=None,
        gt=0,
        description="Maximum completion tokens per single-turn call.",
    )
    timeout_sec: float | None = Field(
        default=None,
        gt=0.0,
        description="Per-request HTTP timeout in seconds.",
    )


def strip_artifact_instruction(instruction: str) -> str:
    """Recover the upstream MathArena prompt (minus trailing newline) from Harbor instruction.md."""
    suffix = f"\n\n{ARTIFACT_INSTRUCTION}"
    text = instruction.rstrip("\n")
    if text.endswith(suffix):
        return text[: -len(suffix)]
    raise ValueError(
        "Harbor instruction.md did not end with expected ARTIFACT_INSTRUCTION"
    )


class ArxivMathSingleCallAgent(BaseAgent):
    """Harbor Scenario-3 wrapper matching eth-sri/matharena PureModelSolver (single turn, no tools)."""

    capabilities = AgentCapabilities(base_url=True, reasoning_effort=True)
    options_model = ArxivMathSingleCallOptions

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        reasoning_effort: str | None = None,
        max_completion_tokens: int | None = None,
        timeout_sec: float | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            logs_dir=logs_dir,
            model_name=model_name,
            reasoning_effort=reasoning_effort,
            max_completion_tokens=max_completion_tokens,
            timeout_sec=timeout_sec,
            **kwargs,
        )
        opts = self.options
        resolved_effort = (
            reasoning_effort
            if reasoning_effort is not None
            else (
                opts.reasoning_effort
                if opts is not None and opts.reasoning_effort is not None
                else (os.environ.get("ARXIVMATH_REASONING_EFFORT") or None)
            )
        )
        resolved_max_tokens = (
            max_completion_tokens
            if max_completion_tokens is not None
            else (
                opts.max_completion_tokens
                if opts is not None and opts.max_completion_tokens is not None
                else (
                    int(os.environ["ARXIVMATH_MAX_COMPLETION_TOKENS"])
                    if os.environ.get("ARXIVMATH_MAX_COMPLETION_TOKENS")
                    else DEFAULT_MAX_COMPLETION_TOKENS
                )
            )
        )
        resolved_timeout = (
            timeout_sec
            if timeout_sec is not None
            else (
                opts.timeout_sec
                if opts is not None and opts.timeout_sec is not None
                else (
                    float(os.environ["ARXIVMATH_TIMEOUT_SEC"])
                    if os.environ.get("ARXIVMATH_TIMEOUT_SEC")
                    else DEFAULT_TIMEOUT_SEC
                )
            )
        )
        self.reasoning_effort = resolved_effort
        self.max_completion_tokens = int(resolved_max_tokens)
        self.timeout_sec = float(resolved_timeout)

    @staticmethod
    def name() -> str:
        return "arxivmath-single-call"

    def version(self) -> str | None:
        return "0.1.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        if not self.model_name:
            raise ValueError("model_name is required (e.g. openai/gpt-6.1-sol)")
        model_id = self.model_name.split("/", 1)[-1]
        native_prompt = strip_artifact_instruction(instruction)

        result = await asyncio.to_thread(
            call_single_completion,
            prompt=native_prompt,
            model=model_id,
            reasoning_effort=self.reasoning_effort,
            max_completion_tokens=self.max_completion_tokens,
            timeout_sec=self.timeout_sec,
            base_url=self._base_url,
        )

        self.logs_dir.mkdir(parents=True, exist_ok=True)
        local_answer = self.logs_dir / "answer.txt"
        local_answer.write_text(result["content"], encoding="utf-8", newline="\n")
        (self.logs_dir / "parity_trace.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        await environment.exec("mkdir -p /logs/artifacts")
        await environment.upload_file(local_answer, "/logs/artifacts/answer.txt")

        context.n_input_tokens = result["prompt_tokens"]
        context.n_output_tokens = result["completion_tokens"]
        context.metadata = {
            "returned_model": result["returned_model"],
            "reasoning_effort": result["reasoning_effort"],
            "max_completion_tokens": result["max_completion_tokens"],
            "timeout_sec": result["timeout_sec"],
            "finish_reason": result["finish_reason"],
            "prompt_sha256": result["prompt_sha256"],
            "elapsed_sec": result["elapsed_sec"],
        }
