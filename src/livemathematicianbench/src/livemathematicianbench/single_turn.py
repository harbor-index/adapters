"""Shared one-request configuration for Harbor and the native runner."""

import hashlib
import json
import os
from urllib.parse import urlsplit

SYSTEM = "You are an expert mathematician. Answer accurately."
SUFFIX = "\n\nWrite your response to /logs/artifacts/answer.txt."
EFFORT = "medium"
TIMEOUT = 600.0
OPENROUTER_URL = "https://openrouter.ai/api/v1"
PARITY_PROFILE = "deepinfra-fp8"


class ConfigurationError(ValueError):
    """Invalid host settings, before a model can be evaluated."""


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


def request_for(instruction: str, model_id: str) -> dict:
    text = instruction.removesuffix("\n")
    if not model_id or not model_id.strip():
        raise ConfigurationError("Specify an explicit model ID")
    if not text.endswith(SUFFIX):
        raise ConfigurationError(
            "SingleTurnAgent needs the generated instruction ending in the answer "
            "file directive. Remove extra_instructions and extra_instruction_paths."
        )
    return {
        "model": model_id,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": text.removesuffix(SUFFIX)},
        ],
        "reasoning_effort": EFFORT,
    }


def request_hash(request: dict) -> str:
    return hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()


def make_client(profile: str | None = None):
    """Run only on the host. Never put API credentials into the task environment."""
    from openai import OpenAI

    base = os.environ.get("LMB_BASE_URL", "")
    key = os.environ.get("LMB_API_KEY", "")
    try:
        url = urlsplit(base)
        port = url.port
    except ValueError:
        raise ConfigurationError("Invalid LMB_BASE_URL") from None
    if (
        not key
        or not key.isascii()
        or not key.isprintable()
        or any(char.isspace() for char in key + base)
        or not base.isprintable()
        or url.scheme != "https"
        or not url.hostname
        or port == 0
        or url.username is not None
        or url.query
        or url.fragment
    ):
        raise ConfigurationError("Set LMB_API_KEY and an HTTPS LMB_BASE_URL")
    if profile is not None and base.removesuffix("/") != OPENROUTER_URL:
        raise ConfigurationError(f"The parity profile requires {OPENROUTER_URL}")
    return OpenAI(api_key=key, base_url=base, timeout=TIMEOUT, max_retries=0)
