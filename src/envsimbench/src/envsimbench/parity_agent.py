"""Single-call LLM Harbor agent matching upstream EnvSimBench Evaluation/10.eval_model.py."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from harbor.agents.agent_auth_resolution import ModelConnectionSpec, ProviderAccess
from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.options import AgentOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.model_api_format import ModelApiFormat
from pydantic import Field

from envsimbench.parity_client import (
    call_single_completion,
    extract_upstream_messages_from_instruction,
)

DEFAULT_MAX_COMPLETION_TOKENS = 16384
DEFAULT_TIMEOUT_SEC = 90.0


class EnvsimbenchSingleCallOptions(AgentOptions):
    """Validated user-facing options for EnvsimbenchSingleCallAgent."""

    max_completion_tokens: int | None = Field(
        default=None,
        gt=0,
        description="Maximum completion tokens per single-turn call.",
    )
    temperature: float | None = Field(
        default=None,
        ge=0.0,
        le=2.0,
        description="Sampling temperature (omit for reasoning models that reject temperature).",
    )
    timeout_sec: float | None = Field(
        default=None,
        gt=0.0,
        description="Per-request HTTP timeout in seconds.",
    )


class EnvsimbenchSingleCallAgent(BaseAgent):
    """Harbor Scenario-3 wrapper matching cookieApril/EnvSimBench Evaluation/10.eval_model.py."""

    capabilities = AgentCapabilities(base_url=True, reasoning_effort=True)
    options_model = EnvsimbenchSingleCallOptions
    MODEL_CONNECTION = ModelConnectionSpec(
        default_provider="openai",
        agent_provider_access=ProviderAccess(
            api_key_candidate_names=["OPENAI_API_KEY"],
            base_url_candidate_names=["OPENAI_BASE_URL"],
        ),
        api_key_destination_names={"default": "OPENAI_API_KEY"},
        base_url_destination_names={"default": "OPENAI_BASE_URL"},
        supported_api_formats=[ModelApiFormat.OPENAI_CHAT_COMPLETIONS],
        default_api_format_by_provider={
            "default": ModelApiFormat.OPENAI_CHAT_COMPLETIONS
        },
    )

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        reasoning_effort: str | None = None,
        max_completion_tokens: int | None = None,
        temperature: float | None = None,
        timeout_sec: float | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            logs_dir=logs_dir,
            model_name=model_name,
            reasoning_effort=reasoning_effort,
            max_completion_tokens=max_completion_tokens,
            temperature=temperature,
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
                else (os.environ.get("ENVSIMBENCH_REASONING_EFFORT") or None)
            )
        )
        resolved_max_tokens = (
            max_completion_tokens
            if max_completion_tokens is not None
            else (
                opts.max_completion_tokens
                if opts is not None and opts.max_completion_tokens is not None
                else (
                    int(os.environ["ENVSIMBENCH_MAX_COMPLETION_TOKENS"])
                    if os.environ.get("ENVSIMBENCH_MAX_COMPLETION_TOKENS")
                    else DEFAULT_MAX_COMPLETION_TOKENS
                )
            )
        )
        resolved_temp = (
            temperature
            if temperature is not None
            else (
                opts.temperature
                if opts is not None and opts.temperature is not None
                else (
                    float(os.environ["ENVSIMBENCH_TEMPERATURE"])
                    if os.environ.get("ENVSIMBENCH_TEMPERATURE")
                    else None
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
                    float(os.environ["ENVSIMBENCH_TIMEOUT_SEC"])
                    if os.environ.get("ENVSIMBENCH_TIMEOUT_SEC")
                    else DEFAULT_TIMEOUT_SEC
                )
            )
        )
        self.reasoning_effort = resolved_effort
        self.max_completion_tokens = int(resolved_max_tokens)
        self.temperature = resolved_temp
        self.timeout_sec = float(resolved_timeout)

    @staticmethod
    def name() -> str:
        return "envsimbench-single-call"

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
            raise ValueError(
                "model_name is required (e.g. openai/gpt-5.4-mini-2026-03-17)"
            )
        model_id = self.model_name.split("/", 1)[-1]
        messages = extract_upstream_messages_from_instruction(instruction)
        effective_base_url = self._execution_base_url

        result = await asyncio.to_thread(
            call_single_completion,
            messages=messages,
            model=model_id,
            reasoning_effort=self.reasoning_effort,
            temperature=self.temperature,
            max_completion_tokens=self.max_completion_tokens,
            timeout_sec=self.timeout_sec,
            base_url=effective_base_url,
        )

        self.logs_dir.mkdir(parents=True, exist_ok=True)
        local_pred = self.logs_dir / "prediction.json"
        local_pred.write_text(result["content"], encoding="utf-8", newline="\n")
        (self.logs_dir / "parity_trace.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

        mkdir_res = await environment.exec("mkdir -p /logs/artifacts")
        if mkdir_res.return_code != 0:
            raise RuntimeError(
                f"Failed to create /logs/artifacts in agent container "
                f"(exit {mkdir_res.return_code}): {mkdir_res.stderr or mkdir_res.stdout}"
            )
        await environment.upload_file(local_pred, "/logs/artifacts/prediction.json")

        context.n_input_tokens = result["prompt_tokens"]
        context.n_output_tokens = result["completion_tokens"]
        context.n_cache_tokens = result["cached_tokens"]
        context.metadata = {
            "returned_model": result["returned_model"],
            "reasoning_effort": result["reasoning_effort"],
            "temperature": result["temperature"],
            "max_completion_tokens": result["max_completion_tokens"],
            "timeout_sec": result["timeout_sec"],
            "finish_reason": result["finish_reason"],
            "prompt_sha256": result["prompt_sha256"],
            "request_sha256": result["request_sha256"],
            "elapsed_sec": result["elapsed_sec"],
            "reasoning_tokens": result["reasoning_tokens"],
        }
