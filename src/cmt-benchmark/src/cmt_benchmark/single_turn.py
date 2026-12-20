"""OpenAI-compatible CMT requests, shared by native and Harbor runs."""

import hashlib
import json
import os
from urllib.parse import urlsplit

from .adapter import SYSTEM_INSTRUCTION

SUFFIX = "\n\nWrite your complete response to /logs/artifacts/answer.txt."
OPENROUTER_URL = "https://openrouter.ai/api/v1"
PARITY_PROFILE = "deepinfra-fp8"


class ConfigurationError(ValueError):
    """The requested run cannot faithfully reproduce the CMT query."""


def request_for(instruction: str, model_id: str) -> dict:
    """Reconstruct query_openai_async's two messages without trimming the prompt."""
    if not model_id or not model_id.isprintable() or any(c.isspace() for c in model_id):
        raise ConfigurationError("Specify one explicit model ID")
    prefix = SYSTEM_INSTRUCTION + "\n\n"
    text = instruction.removesuffix("\n")
    if (
        not text.startswith(prefix)
        or not text.endswith(SUFFIX)
        or text.count(SUFFIX) != 1
    ):
        raise ConfigurationError(
            "Expected the generated CMT instruction. Remove extra_instructions "
            "and extra_instruction_paths."
        )
    prompt = text[len(prefix) : -len(SUFFIX)]
    if not prompt.strip():
        raise ConfigurationError("The CMT prompt is empty")
    return {
        "model": model_id,
        "messages": [
            {"role": "system", "content": SYSTEM_INSTRUCTION},
            {"role": "user", "content": prompt},
        ],
    }


def request_hash(request: dict) -> str:
    return hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()


def completion_options(profile: str | None) -> dict:
    if profile is None:
        return {}
    if profile != PARITY_PROFILE:
        raise ConfigurationError(f"Expected profile={PARITY_PROFILE} or no profile")
    return {
        "max_tokens": 65536,
        "extra_body": {
            "provider": {
                "only": ["deepinfra/fp8"],
                "allow_fallbacks": False,
                "require_parameters": True,
                "max_price": {"prompt": 0.2, "completion": 0.6},
            }
        },
    }


def make_client(profile: str | None = None):
    """Read credentials only on the host, with no implicit SDK endpoint fallback."""
    base = os.environ.get("CMT_BASE_URL", "")
    key = os.environ.get("CMT_API_KEY", "")
    try:
        url = urlsplit(base)
        port = url.port
    except ValueError:
        raise ConfigurationError("Invalid CMT_BASE_URL") from None
    if (
        not key
        or not key.isascii()
        or not (key + base).isprintable()
        or any(c.isspace() for c in key + base)
        or url.scheme != "https"
        or not url.hostname
        or port == 0
        or url.username is not None
        or any(c in base for c in "?#\\")
    ):
        raise ConfigurationError("Set CMT_API_KEY and an HTTPS CMT_BASE_URL")
    if profile is not None and (
        profile != PARITY_PROFILE or base.removesuffix("/") != OPENROUTER_URL
    ):
        raise ConfigurationError(f"Use profile={PARITY_PROFILE} with {OPENROUTER_URL}")

    from openai import AsyncOpenAI

    return AsyncOpenAI(api_key=key, base_url=base, timeout=600.0, max_retries=0)
