"""Shared single-call baseline. Run with Harbor's LiteLLM dependency on the host."""

import hashlib
import json


def build_prompt(instruction: str, history: str) -> str:
    return (
        f"{instruction.strip()}\n\n"
        "The host will write your answer to the requested file. "
        "Return only the JSON object. The full history follows as JSONL.\n"
        f"{history.rstrip()}\n"
    )


def parse_prediction(content: str | None) -> dict | None:
    """Accept a single JSON object, optionally enclosed in one Markdown fence."""
    if not isinstance(content, str):
        return None
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if (
            len(lines) < 3
            or lines[0][3:].strip().casefold() not in ("", "json")
            or lines[-1].strip() != "```"
        ):
            return None
        text = "\n".join(lines[1:-1])
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


async def predict(model: str, prompt: str) -> tuple[dict, dict]:
    """An overflow or unreadable response gets zero. Surface infrastructure errors."""
    from litellm import ContextWindowExceededError, acompletion

    metadata = {"prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}
    try:
        response = await acompletion(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=8192,
            timeout=1800,
            num_retries=0,
        )
    except ContextWindowExceededError:
        return {}, {**metadata, "status": "context_overflow"}

    usage = getattr(response, "usage", None)
    if usage is not None:
        metadata.update(
            n_input_tokens=usage.prompt_tokens, n_output_tokens=usage.completion_tokens
        )
    value = parse_prediction(response.choices[0].message.content)
    if value is None:
        return {}, {**metadata, "status": "unparseable"}
    return value, {**metadata, "status": "parsed"}
