"""Shared single-call OpenAI-compatible completion client for arXivMath parity."""

from __future__ import annotations

import hashlib
import os
import time
from typing import Any

from openai import OpenAI


def call_single_completion(
    *,
    prompt: str,
    model: str,
    reasoning_effort: str | None = None,
    max_completion_tokens: int = 16384,
    timeout_sec: float = 180.0,
    max_retries: int = 4,
    base_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Execute one single-turn OpenAI-compatible completion matching upstream PureModelSolver."""
    resolved_key = api_key or os.environ.get("OPENAI_API_KEY")
    if not resolved_key:
        raise RuntimeError("OPENAI_API_KEY is required for arXivMath parity runs")
    resolved_base_url = base_url or os.environ.get("OPENAI_BASE_URL") or None

    client = OpenAI(
        api_key=resolved_key,
        base_url=resolved_base_url,
        timeout=timeout_sec,
        max_retries=0,
    )
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_completion_tokens": max_completion_tokens,
    }
    if reasoning_effort:
        kwargs["reasoning_effort"] = reasoning_effort

    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            t0 = time.monotonic()
            resp = client.chat.completions.create(**kwargs)
            elapsed = time.monotonic() - t0
            choice = resp.choices[0]
            content = choice.message.content or ""
            usage = resp.usage
            prompt_tokens = (
                getattr(usage, "prompt_tokens", None)
                or getattr(usage, "input_tokens", 0)
                or 0
            )
            completion_tokens = (
                getattr(usage, "completion_tokens", None)
                or getattr(usage, "output_tokens", 0)
                or 0
            )
            return {
                "requested_model": model,
                "returned_model": getattr(resp, "model", model),
                "reasoning_effort": reasoning_effort,
                "max_completion_tokens": max_completion_tokens,
                "timeout_sec": timeout_sec,
                "finish_reason": choice.finish_reason,
                "content": content,
                "prompt_tokens": int(prompt_tokens),
                "completion_tokens": int(completion_tokens),
                "elapsed_sec": round(elapsed, 3),
                "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            }
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt == max_retries:
                break
            time.sleep(min(2**attempt, 15))
    raise RuntimeError(
        f"API completion failed after {max_retries} attempts: {last_exc}"
    ) from last_exc
