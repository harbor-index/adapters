"""Shared single-call OpenAI-compatible client and prompt builder for EnvSimBench parity.

Uses pure Python standard library (`urllib.request`) so it works without extra
runtime dependencies inside both the adapter venv and Harbor's tool environment.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

# Delimiter regexes matching task-template/instruction.md exactly
_INSTRUCTION_RE = re.compile(
    r"### Environment code\n\n```python\n(?P<env_code>[\s\S]*?)\n```\n\n"
    r"### Initial config\n\n```json\n(?P<config_before>[\s\S]*?)\n```\n\n"
    r"### Tool call\n\n```\n(?P<call_str>[\s\S]*?)\n```",
)

# HTTP status codes that are deterministic client/auth errors and should fail fast.
_NON_RETRYABLE_HTTP_CODES = frozenset({400, 401, 403, 404, 422})


def build_upstream_messages(
    env_code: str,
    config_before_json: str,
    call_str: str,
) -> list[dict[str, str]]:
    """Construct exact upstream system/user messages from Evaluation/10.eval_model.py."""
    system_prompt = (
        f"Environment code:\n\n{env_code}\n\n"
        f"Initial config:\n{config_before_json}\n\n"
        "Instructions: You are given the environment code and the initial config. "
        "A tool call will be provided; you must predict the environment's textual feedback "
        "(exact output string) and any configuration changes that result from executing the tool. "
        "Only report config changes using types: add, modify, delete. "
        'Output ONLY a JSON object with keys: "feedback": string, '
        '"config_changes": [{"type":..., "path":..., "value": ...}]. '
        'If no config change, set "config_changes": []. Do not output other text.'
    )
    user_prompt = f"Tool call: {call_str}\n\nReturn the JSON as specified."
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def extract_upstream_messages_from_instruction(
    instruction: str,
) -> list[dict[str, str]]:
    """Recover exact upstream system/user messages from Harbor's instruction.md."""
    text = instruction.replace("\r\n", "\n")
    m = _INSTRUCTION_RE.search(text)
    if not m:
        raise ValueError(
            "Harbor instruction.md did not match expected EnvSimBench sections "
            "(### Environment code / ### Initial config / ### Tool call)."
        )
    return build_upstream_messages(
        env_code=m.group("env_code"),
        config_before_json=m.group("config_before"),
        call_str=m.group("call_str"),
    )


def messages_sha256(messages: list[dict[str, str]]) -> str:
    """Deterministic SHA-256 over canonical serialized chat messages."""
    canonical = json.dumps(messages, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def request_sha256(payload: dict[str, Any]) -> str:
    """Deterministic SHA-256 over the full effective API request payload."""
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def call_single_completion(
    *,
    messages: list[dict[str, str]],
    model: str,
    reasoning_effort: str | None = None,
    temperature: float | None = None,
    max_completion_tokens: int = 16384,
    timeout_sec: float = 90.0,
    max_retries: int = 3,
    base_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Execute one single-turn OpenAI-compatible chat completion.

    Default retry budget (3 attempts x 90 s + <= 6 s backoff) fits safely within
    the 300 s `[agent].timeout_sec` configured in task.toml.
    """
    resolved_key = api_key or os.environ.get("OPENAI_API_KEY")
    if not resolved_key:
        raise RuntimeError("OPENAI_API_KEY is required for EnvSimBench parity runs")

    resolved_base = (
        base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
    ).rstrip("/")
    url = f"{resolved_base}/chat/completions"

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_completion_tokens": max_completion_tokens,
    }
    if reasoning_effort:
        payload["reasoning_effort"] = reasoning_effort
    if temperature is not None:
        payload["temperature"] = temperature

    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {resolved_key}",
        "Content-Type": "application/json",
        "User-Agent": "harbor-envsimbench-parity/0.1.0",
    }

    prompt_hash = messages_sha256(messages)
    req_hash = request_sha256(payload)
    last_exc: Exception | None = None

    for attempt in range(1, max_retries + 1):
        try:
            t0 = time.monotonic()
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            elapsed = time.monotonic() - t0
            choice = data["choices"][0]
            content = choice["message"].get("content") or ""
            usage = data.get("usage") or {}
            prompt_tokens = int(
                usage.get("prompt_tokens") or usage.get("input_tokens") or 0
            )
            completion_tokens = int(
                usage.get("completion_tokens") or usage.get("output_tokens") or 0
            )
            pt_details = usage.get("prompt_tokens_details") or {}
            cached_tokens = int(pt_details.get("cached_tokens") or 0)
            ct_details = usage.get("completion_tokens_details") or {}
            reasoning_tokens = int(ct_details.get("reasoning_tokens") or 0)

            returned_model = data.get("model")
            if not isinstance(returned_model, str) or not returned_model.strip():
                returned_model = "unknown"

            return {
                "requested_model": model,
                "returned_model": returned_model,
                "reasoning_effort": reasoning_effort,
                "temperature": temperature,
                "max_completion_tokens": max_completion_tokens,
                "timeout_sec": timeout_sec,
                "finish_reason": choice.get("finish_reason"),
                "content": content,
                "prompt_tokens": prompt_tokens,
                "cached_tokens": cached_tokens,
                "completion_tokens": completion_tokens,
                "reasoning_tokens": reasoning_tokens,
                "elapsed_sec": round(elapsed, 3),
                "prompt_sha256": prompt_hash,
                "request_sha256": req_hash,
            }
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:400]
            except OSError:
                err_body = ""
            last_exc = RuntimeError(f"HTTP {exc.code}: {err_body}")
            if exc.code in _NON_RETRYABLE_HTTP_CODES:
                break
            if attempt < max_retries:
                time.sleep(min(2**attempt, 10))
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            json.JSONDecodeError,
            KeyError,
        ) as exc:
            last_exc = exc
            if attempt < max_retries:
                time.sleep(min(2**attempt, 10))

    raise RuntimeError(
        f"API completion failed after {max_retries} attempts: {last_exc}"
    ) from last_exc
