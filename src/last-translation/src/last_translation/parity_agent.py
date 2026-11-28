"""`ltb-direct`: Harbor port of the Last Translation Benchmark's translation call.

Upstream does not run an agent. For each item, its server builds the
translation prompt (`translate_openrouter`) and makes one chat-completions call
(`call_llm`: one user message, `seed=0`, no other parameters), then replaces a
degenerate reply with '"teapot"'. This agent makes the same call from inside
Harbor, so the parity experiment compares the same generation on both sides:

- prompt: `instruction.md` is upstream's prompt followed by the
  "Where to write the answer" block; the agent drops the block, so the text
  sent is upstream's prompt byte for byte (unit-tested);
- call: `chat.completions.create(model, messages=[{"role": "user", ...}], seed=0)`
  against the OpenAI-compatible endpoint in OPENAI_BASE_URL (the original-side
  runner, parity/run_original.py, sends the identical request);
- reply: upstream's reply rules (doomloop and "our " rules), then written
  unchanged to /app/output/translation.txt.

A reply with no content is written as an empty translation, which scores 0, as
upstream's leaderboard export does (scripts/40-mt_to_leaderboard.py submits ""
for an item with no translation). A request the endpoint rejects as bad or
unprocessable (HTTP 400/422) gets the translation "teapot", as upstream's client
does with the server's 418 for such requests. Any other failed call raises
Harbor's UnknownApiError, so the trial's reward is marked invalid and the trial
is run again; the original-side runner treats each case the same way. For every
trial, request_meta.json in the agent log records the outcome, the request
settings, the API base URL (no credentials) and the served model name; error
text is stored only with the key and token-like strings removed.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.agents.installed.base import UnknownApiError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.error_policy import policy_for

from .adapter import (
    ANSWER_HEADING,
    OUTPUT_PATH,
    REQUEST_TIMEOUT_SEC,
    clean_base_url,
    scrub,
)
from .upstream import REJECTED_REPLY, REJECTED_STATUS, UPSTREAM_COMMIT, upstream_reply

ANSWER_MARKER = f"\n\n{ANSWER_HEADING}\n"


def upstream_prompt_from_instruction(instruction: str) -> str:
    """The instruction without the appended answer-location block."""
    if ANSWER_MARKER not in instruction:
        raise ValueError(f"instruction.md has no {ANSWER_HEADING!r} block")
    return instruction.rsplit(ANSWER_MARKER, 1)[0]


def api_base() -> str:
    """The endpoint the OpenAI client calls: scheme, host, port, path; no credentials."""
    return clean_base_url(os.environ.get("OPENAI_BASE_URL"))


def _scrubbed_copy(exc: Exception, message: str) -> Exception:
    """An exception with the same class name (Harbor picks its error policy by name) and a scrubbed message."""
    return type(type(exc).__name__, (RuntimeError,), {"__module__": __name__})(message)


def build_request(model_name: str, prompt: str) -> dict[str, Any]:
    """The chat-completions arguments upstream's `call_llm` sends."""
    model = model_name.split("/", 1)[1] if model_name.startswith("openai/") else model_name
    return {"model": model, "messages": [{"role": "user", "content": prompt}], "seed": 0}


class LTBDirectAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "ltb-direct"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        try:
            await self._run(instruction, environment, context)
        except Exception as exc:
            if type(exc).__module__.startswith("harbor"):
                raise
            # Error text can carry the key (some proxies echo it), and Harbor
            # stores the message and traceback, so only a scrubbed copy leaves.
            message = f"ltb-direct did not deliver a reply ({type(exc).__name__}: {scrub(str(exc))})"
            if policy_for(type(exc).__name__).has_valid_reward:
                raise UnknownApiError(message) from None
            raise _scrubbed_copy(exc, message) from None

    async def _run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        from importlib import metadata

        from openai import APIStatusError, OpenAI

        if not self.model_name:
            raise ValueError("ltb-direct needs a model name")
        prompt = upstream_prompt_from_instruction(instruction)
        args = build_request(self.model_name, prompt)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        meta: dict[str, Any] = {
            "agent": f"{self.name()}@{self.version()}",
            "model": args["model"],
            "seed": args["seed"],
            "upstream_commit": UPSTREAM_COMMIT,
            "api_base": api_base(),
            "openai_version": metadata.version("openai"),
            "harbor_version": metadata.version("harbor"),
            "outcome": "started",
        }

        def write_meta() -> None:
            (self.logs_dir / "request_meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

        write_meta()
        client = OpenAI(max_retries=0, timeout=REQUEST_TIMEOUT_SEC)
        try:
            response = await asyncio.to_thread(client.chat.completions.create, **args)
        except APIStatusError as exc:
            if exc.status_code not in REJECTED_STATUS:
                meta.update(outcome="api_failure", error_type=type(exc).__name__, status=exc.status_code,
                            error=scrub(str(exc)))
                write_meta()
                raise
            # upstream: the server answers 418 for a request the provider rejects
            # as bad or unprocessable, and the client turns it into "teapot"
            response, content, text = None, None, REJECTED_REPLY
            meta.update(rejected_status=exc.status_code, error=scrub(str(exc)))
        except Exception as exc:
            meta.update(outcome="api_failure", error_type=type(exc).__name__, error=scrub(str(exc)))
            write_meta()
            raise
        if response is not None:
            content = response.choices[0].message.content
            # upstream: call_llm returns None for a reply with no content; the
            # leaderboard export then submits "" for the item, which fails every rule
            reply = upstream_reply(None if content is None else str(content))
            text = "" if reply is None else reply
            usage = getattr(response, "usage", None)
            context.n_input_tokens = getattr(usage, "prompt_tokens", None)
            context.n_output_tokens = getattr(usage, "completion_tokens", None)
            meta.update(served_model=getattr(response, "model", None), response_id=getattr(response, "id", None))
        meta.update(
            outcome="ok",
            input_tokens=context.n_input_tokens,
            output_tokens=context.n_output_tokens,
            reply_chars=len(text),
            reply_was_none=response is not None and content is None,
            reply_replaced=content is not None and text != str(content),
        )
        write_meta()
        try:
            (self.logs_dir / "translation.txt").write_bytes(text.encode("utf-8"))
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "translation.txt"
                out.write_bytes(text.encode("utf-8"))
                await environment.exec("mkdir -p /app/output")
                await environment.upload_file(out, OUTPUT_PATH)
        except BaseException:
            meta["outcome"] = "reply_not_delivered"
            write_meta()
            raise
