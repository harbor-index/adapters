"""Single-shot Harbor agent that mirrors VeriContest's ProofGen Model track.

Upstream (benchmarks/verus/evaluation/vceval/generate.py at the pinned commit)
sends one prompt per problem, built from ``prompts/spec_code2proof.md`` with the
problem's ``code_spec.rs`` substituted for ``{{verus_program}}``, makes one
API call with no tools or feedback, and keeps the first fenced code block of
the reply (``extract_program(..., "first")``). This agent does the same from
the Harbor side:

1. takes ``code_spec.rs`` verbatim from the task instruction ("Program to
   verify" block) and renders the vendored upstream template, whose SHA-256 is
   checked against upstream's;
2. makes one OpenAI-compatible Chat Completions request (upstream's
   ``openai-chat`` backend: one user message, ``n = 1``, optional
   ``max_tokens``, ``temperature`` and ``extra_body``), with up to 8 retries
   on transport errors only; a returned response is never resampled;
3. extracts the program with upstream's rule and writes it to
   ``/workspace/solution.rs``. If nothing is extracted, nothing is written and
   the task scores 0, as upstream scores a failed generation.

It does not run Verus or use the container otherwise. Each trial logs the
prompt, its SHA-256 (compare with ``prompt_sha256`` in upstream's
trajectories), the request parameters and the raw response to
``agent/vericontest_single_shot.json``.

Run from the adapters repository root, for example:

    PYTHONPATH=src/vericontest/src harbor run -p datasets/vericontest-parity \\
        --agent-import-path vericontest.parity_agent:VeriContestSingleShotAgent \\
        -m deepseek/<exact-model-id> \\
        --ak api_base_url=https://api.deepseek.com --ak api_key_env=DEEPSEEK_API_KEY \\
        --ak max_output_tokens=16384 --ak temperature=0 \\
        --ak 'extra_body={"thinking": {"type": "disabled"}}'

The model ID sent to the API is ``api_model`` if given, otherwise the model
name with its ``provider/`` prefix removed.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

PROMPT_TEMPLATE = Path(__file__).parent / "prompts" / "spec_code2proof.md"
# sha256 of benchmarks/verus/evaluation/prompts/spec_code2proof.md at the pinned commit.
PROMPT_TEMPLATE_SHA256 = "07437d0d39554357c23c932dbeb64f5e1a62e43e187649c62e113093038ef9fa"
PROMPT_PLACEHOLDER = "{{verus_program}}"

# vceval/config.py GENERATION["max_transport_retries"]; the client timeout is upstream's.
MAX_TRANSPORT_RETRIES = 8
CLIENT_TIMEOUT_SEC = 3600

# vceval/extract.py
CODE_FENCE_RE = re.compile(r"```(?:rust)?\s*\n?(.*?)```", re.DOTALL)

# Fields upstream's request_settings.RESERVED_FIELDS keeps out of extra_body.
RESERVED_FIELDS = frozenset(
    {
        "model", "model_name", "messages", "prompt", "input", "instructions", "system",
        "previous_response_id", "conversation", "tools", "tool_choice", "functions", "function_call",
        "max_tokens", "max_completion_tokens", "max_output_tokens", "max_new_tokens",
        "min_tokens", "min_new_tokens", "n", "best_of", "num_return_sequences",
        "temperature", "top_p", "top_k", "min_p", "typical_p", "do_sample",
        "stop", "stop_sequences", "stream", "stream_options", "extra_body",
    }
)  # fmt: skip

SOLUTION_PATH = "/workspace/solution.rs"
PROGRAM_HEADING = "## Program to verify"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def program_from_instruction(instruction: str) -> str:
    """``code_spec.rs`` exactly as the adapter wrote it into the instruction.

    The adapter renders the program verbatim between a "```rust" line and the
    instruction's final "\\n```" line.
    """
    start = instruction.find(PROGRAM_HEADING)
    if start < 0:
        raise ValueError(f"instruction has no {PROGRAM_HEADING!r} section")
    fence = instruction.find("```rust\n", start)
    end = instruction.rfind("\n```")
    if fence < 0 or end < fence:
        raise ValueError("instruction has no program block")
    # The "\n" at ``end`` belongs to the template, not to the program.
    return instruction[fence + len("```rust\n") : end]


def build_prompt(program: str) -> str:
    template = PROMPT_TEMPLATE.read_text()
    if sha256(template) != PROMPT_TEMPLATE_SHA256:
        raise RuntimeError(f"{PROMPT_TEMPLATE} differs from the upstream prompt")
    return template.replace(PROMPT_PLACEHOLDER, program)


def extract_program(response: str) -> str | None:
    """Upstream ``extract_program(response, "first")``."""
    m = CODE_FENCE_RE.search(response)
    code = m.group(1).strip() if m and m.group(1).strip() else (response.strip() or None)
    return None if code is None else code + "\n"


def _check_extra_body(node: Any, path: str = "") -> None:
    if isinstance(node, dict):
        for key, child in node.items():
            if key in RESERVED_FIELDS:
                raise ValueError(f"extra_body cannot set {path + key!r}")
            _check_extra_body(child, f"{path}{key}.")
    elif isinstance(node, list):
        for child in node:
            _check_extra_body(child, path)


class VeriContestSingleShotAgent(BaseAgent):
    """One request per task with upstream's ProofGen prompt; no tools, no feedback."""

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        *args: Any,
        api_base_url: str | None = None,
        api_key_env: str = "OPENAI_API_KEY",
        api_model: str | None = None,
        max_output_tokens: int | str | None = None,
        temperature: float | str | None = None,
        extra_body: dict | str | None = None,
        **kwargs: Any,
    ):
        super().__init__(logs_dir, model_name, *args, **kwargs)
        if not model_name and not api_model:
            raise ValueError("pass a model (-m) or api_model")
        self.api_base_url = api_base_url or os.environ.get("OPENAI_BASE_URL")
        self.api_key_env = api_key_env
        self.api_model = api_model or (model_name or "").split("/", 1)[-1]
        self.max_output_tokens = int(max_output_tokens) if max_output_tokens not in (None, "") else None
        self.temperature = float(temperature) if temperature not in (None, "") else None
        if isinstance(extra_body, str):
            extra_body = json.loads(extra_body) if extra_body.strip() else {}
        self.extra_body: dict = extra_body or {}
        if not isinstance(self.extra_body, dict):
            raise TypeError("extra_body must be a JSON object")
        _check_extra_body(self.extra_body)
        if self.max_output_tokens is not None and self.max_output_tokens <= 0:
            raise ValueError("max_output_tokens must be positive")
        if self.temperature is not None and self.temperature < 0:
            raise ValueError("temperature must be nonnegative")

    @staticmethod
    def name() -> str:
        return "vericontest-single-shot"

    def version(self) -> str | None:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    def request_parameters(self, prompt: str) -> dict:
        """Upstream ``request_parameters`` for the ``openai-chat`` backend."""
        params: dict[str, Any] = {
            "model": self.api_model,
            "messages": [{"role": "user", "content": prompt}],
            "n": 1,
        }
        if self.max_output_tokens is not None:
            params["max_tokens"] = self.max_output_tokens
        if self.temperature is not None:
            params["temperature"] = self.temperature
        return params

    def _complete(self, params: dict) -> dict:
        import openai

        client = openai.OpenAI(
            api_key=os.environ.get(self.api_key_env),
            base_url=self.api_base_url,
            max_retries=MAX_TRANSPORT_RETRIES,
            timeout=CLIENT_TIMEOUT_SEC,
        )
        resp = client.chat.completions.create(**params, extra_body=self.extra_body or None)
        choice = resp.choices[0]
        return {
            "text": choice.message.content or "",
            "reasoning": getattr(choice.message, "reasoning_content", None),
            "finish_reason": choice.finish_reason,
            "usage": resp.usage.model_dump() if resp.usage else None,
            "response_id": resp.id,
            "served_model": resp.model,
        }

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        program = program_from_instruction(instruction)
        prompt = build_prompt(program)
        params = self.request_parameters(prompt)
        record: dict[str, Any] = {
            "prompt_template": "spec_code2proof.md",
            "prompt_template_sha256": PROMPT_TEMPLATE_SHA256,
            "prompt_sha256": sha256(prompt),
            "prompt": prompt,
            "request": {
                "backend": "openai-chat",
                "base_url": self.api_base_url,
                "model": self.api_model,
                "max_output_tokens": self.max_output_tokens,
                "temperature": self.temperature,
                "extra_body": self.extra_body,
                "generation_parameters": {**{k: v for k, v in params.items() if k != "messages"}, **self.extra_body},
            },
            "started_at": datetime.now(UTC).isoformat(),
        }
        t0 = time.time()
        solution: str | None = None
        try:
            response = await asyncio.to_thread(self._complete, params)
            record["response"] = response
            solution = extract_program(response["text"])
            record["extraction"] = "ok" if solution is not None else "empty response"
            usage = response.get("usage") or {}
            context.n_input_tokens = usage.get("prompt_tokens") or 0
            context.n_output_tokens = usage.get("completion_tokens") or 0
        except Exception as exc:  # noqa: BLE001  (retries exhausted or request rejected: not resampled)
            record["error"] = f"{type(exc).__name__}: {exc}"
        record["elapsed_sec"] = round(time.time() - t0, 2)
        record["generation_status"] = "produced" if solution is not None else "failed"

        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "vericontest_single_shot.json").write_text(json.dumps(record, indent=2, default=str) + "\n")
        context.metadata = {
            "prompt_sha256": record["prompt_sha256"],
            "generation_status": record["generation_status"],
        }
        if solution is not None:
            local = self.logs_dir / "solution.rs"
            local.write_text(solution)
            await environment.upload_file(local, SOLUTION_PATH)
