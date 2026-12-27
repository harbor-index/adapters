"""Direct-LLM Harbor BaseAgent for PG-LLM Scenario 3 parity evaluation.

Mirrors the upstream ``rohitarorayyc/proteingym-llm`` single-turn Chat Completions
harness (``src/client.py`` and ``src/run.py``) so that Harbor and upstream send
byte-for-byte identical ``(SYSTEM_PROMPT, user_prompt)`` messages, API parameters,
retry semantics, and response acceptance gates to the same model endpoint.
"""

from __future__ import annotations

import asyncio
import email.utils
import hashlib
import json
import math
import os
import random
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from pg_llm.adapter import (
    SYSTEM_PROMPT,
    _HARBOR_OUTPUT_DIRECTIVE,
    _UPSTREAM_OUTPUT_DIRECTIVE,
)

_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_CONSTRAINTS_MARKER = "\n\n## Constraints\n"
_RETRYABLE_STATUS_CODES = frozenset({408, 409, 425, 429})
_ALLOWED_TOKEN_FIELDS = frozenset({"max_tokens", "max_completion_tokens"})
_CANDIDATE_LINE_RE = re.compile(r"^(M\d{2,3})(?:\s+\[[^\]]+\])?:\s+\S", re.MULTILINE)
_SUCCESSFUL_STATUSES = frozenset({"completed", "succeeded", "success", "ok", "ended"})
_SUCCESSFUL_STOP_REASONS = frozenset({"stop", "end_turn", "stop_sequence"})
_RETRY_ONCE_RESPONSE_ERRORS = frozenset(
    {
        "complete ranking not found",
        "empty response",
        "provider response missing model identity",
        "provider response missing required token usage metadata",
    }
)
_RETRY_ONCE_RESPONSE_ERROR_PREFIXES = ("unexpected provider model identity:",)
_DETERMINISTIC_FAILURE_MARKERS = (
    "blocked prompt",
    "content_filter",
    "content filter",
    "does not exist",
    "invalid_request",
    "invalid request",
    "invalid prompt",
    "not found",
    "permission denied",
    "permission",
    "policy",
    "refusal",
    "safety",
    "credit balance is too low",
    "exceeded your current quota",
    "exceeded_current_quota",
    "insufficient balance",
    "insufficient_quota",
    "insufficient_user_quota",
    "please recharge",
    "we've limited access",
    "authentication",
    "invalid api key",
    "unauthorized",
)
_TRANSPORT_EXCEPTION_CLASSES = frozenset(
    {
        "google.auth.exceptions.TransportError",
        "httpx.ConnectError",
        "httpx.ConnectTimeout",
        "httpx.NetworkError",
        "httpx.PoolTimeout",
        "httpx.ReadError",
        "httpx.ReadTimeout",
        "httpx.RemoteProtocolError",
        "httpx.TransportError",
        "httpx.WriteError",
        "httpx.WriteTimeout",
        "openai.APIConnectionError",
        "openai.APITimeoutError",
        "anthropic.APIConnectionError",
        "requests.exceptions.ChunkedEncodingError",
        "requests.exceptions.ConnectionError",
        "requests.exceptions.ContentDecodingError",
        "requests.exceptions.Timeout",
    }
)


def _parse_bool(value: Any, *, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    raise ValueError(f"{field} must be a boolean, got {value!r}")


def _parse_positive_int(value: Any, *, field: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a positive integer, got {value!r}")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a positive integer, got {value!r}") from exc
    if parsed <= 0:
        raise ValueError(f"{field} must be a positive integer, got {value!r}")
    return parsed


def _parse_optional_float(value: Any, *, field: str) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a float, got {value!r}")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a float, got {value!r}") from exc


def _parse_string_list(value: Any, *, field: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return []
        return [item.strip() for item in stripped.split(",") if item.strip()]
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"{field} entries must be non-empty strings, got {item!r}")
            out.append(item.strip())
        return out
    raise ValueError(f"{field} must be a string or list of strings, got {value!r}")


def _validate_env_name(name: str, *, field: str) -> str:
    if not isinstance(name, str) or not _ENV_NAME_RE.fullmatch(name):
        raise ValueError(
            f"{field} must be an environment variable name (not a literal secret or URL): {name!r}"
        )
    return name


def _field(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _jsonable(obj: Any) -> Any:
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return str(obj)


def _atomic_write_text(path: Path, content: str, *, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with tmp_path.open("w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def combined_prompt_sha256(system: str, user: str) -> str:
    """Compute the exact upstream ``proteingym-llm`` combined ``prompt_sha256``."""
    return hashlib.sha256(f"{system}\n---USER---\n{user}".encode("utf-8")).hexdigest()


def reconstruct_upstream_messages(instruction: str) -> tuple[str, str]:
    """Recover exact upstream ``(SYSTEM_PROMPT, user_prompt)`` from Harbor ``instruction.md``.

    Reverses the deterministic file-submission adaptation applied by ``PgLlmAdapter``
    and strips the Harbor-only ``## Constraints`` footer so the model receives the
    exact same system and user messages as ``rohitarorayyc/proteingym-llm``.
    """
    prefix = f"{SYSTEM_PROMPT}\n\n"
    if not instruction.startswith(prefix):
        raise ValueError("Harbor instruction does not start with expected PG-LLM SYSTEM_PROMPT")
    body = instruction[len(prefix) :]
    if _CONSTRAINTS_MARKER not in body:
        raise ValueError("Harbor instruction is missing expected '## Constraints' footer")
    adapted_user, _footer = body.split(_CONSTRAINTS_MARKER, 1)
    if adapted_user.count(_HARBOR_OUTPUT_DIRECTIVE) != 1:
        raise ValueError(
            "Harbor instruction must contain the file-submission output directive exactly once"
        )
    upstream_user = adapted_user.replace(
        _HARBOR_OUTPUT_DIRECTIVE,
        _UPSTREAM_OUTPUT_DIRECTIVE,
        1,
    )
    return SYSTEM_PROMPT, upstream_user


def _extract_candidate_ids(user_prompt: str) -> list[str]:
    """Extract the ordered candidate mutant IDs listed in the prompt (no label access)."""
    seen: set[str] = set()
    ids: list[str] = []
    for match in _CANDIDATE_LINE_RE.finditer(user_prompt):
        mid = match.group(1)
        if mid not in seen:
            seen.add(mid)
            ids.append(mid)
    return ids


def _parse_ranking_preview(text: str, ids: list[str]) -> list[str] | None:
    """Mirror upstream ``prompt.parse_ranking`` to detect unparseable responses for retry-once parity."""
    if not text or not ids:
        return None
    opener = re.search(r'"ranking"\s*:\s*\[', text)
    if opener is not None:
        close_idx = text.find("]", opener.end())
        blob = text[opener.end() : close_idx] if close_idx != -1 else text
    else:
        blob = text
    idset = set(ids)
    seen: set[str] = set()
    order: list[str] = []
    for match in re.finditer(r"M\d{1,3}(?!\d)", blob):
        norm = f"M{int(match.group(0)[1:]):02d}"
        if norm not in idset:
            continue
        if norm in seen:
            return None
        seen.add(norm)
        order.append(norm)
    if len(order) != len(ids):
        return None
    return order


def _is_truncated(result: dict[str, Any]) -> bool:
    """Match upstream ``src/run.py:is_truncated`` output-limit termination checks."""
    values = (
        str(result.get("stop_reason") or "").lower(),
        str(result.get("incomplete_reason") or "").lower(),
    )
    markers = (
        "max_tokens",
        "max_output_tokens",
        "max_completion_tokens",
        "length",
    )
    return any(marker in value for value in values for marker in markers)


_REDACT_SECRET_RE = re.compile(
    r"(?:Bearer\s+\S+|sk-[A-Za-z0-9._-]{8,}|(?:api[_-]?key|token|secret|password)\s*[:=]\s*[^\s,;\"']+)",
    re.IGNORECASE,
)


def _sanitize_base_url(url: str) -> str:
    """Strip any userinfo, query string, or fragment before recording base_url in trace logs."""
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{parsed.port}" if parsed.port is not None else host
    return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))


def _redact_text(text: str | None) -> str | None:
    if text is None:
        return None
    return _REDACT_SECRET_RE.sub("[REDACTED]", text)


def _terminal_failure_reason(result: dict[str, Any]) -> str | None:
    status = str(result.get("status") or "").strip().lower()
    stop_reason = str(result.get("stop_reason") or "").strip().lower()
    if status and status not in _SUCCESSFUL_STATUSES:
        return f"provider response status is not successful: {status}"
    if stop_reason and stop_reason not in _SUCCESSFUL_STOP_REASONS:
        return f"provider stop reason is not successful: {stop_reason}"
    return None


def _is_deterministic_failure(
    *,
    error_text: str | None = None,
    status: str | None = None,
    stop_reason: str | None = None,
    incomplete_reason: str | None = None,
) -> bool:
    details = " ".join(
        str(val or "").strip().lower()
        for val in (error_text, status, stop_reason, incomplete_reason)
    )
    if any(token in details for token in ("rate limit", "rate_limit", "overload")):
        return False
    status_norm = str(status or "").strip().lower()
    if status_norm in {"blocked", "cancelled", "canceled", "failed", "refused"}:
        return True
    return any(marker in details for marker in _DETERMINISTIC_FAILURE_MARKERS)


def _evaluate_response(
    result: dict[str, Any],
    *,
    candidate_ids: list[str],
    accepted_model_ids: list[str],
    require_usage: bool,
) -> tuple[bool, str | None, bool, bool]:
    """Evaluate one provider response using upstream ``src/run.py:record_response`` rules.

    Returns ``(truncated, error, accepted, retry_once_eligible)``.
    """
    text = result.get("text") or ""
    error: str | None = result.get("error") or ("empty response" if not text.strip() else None)
    truncated = _is_truncated(result)

    if not error and not truncated:
        error = _terminal_failure_reason(result)

    response_model_id = result.get("response_model_id")
    if (
        not error
        and not truncated
        and (not isinstance(response_model_id, str) or not response_model_id.strip())
    ):
        error = "provider response missing model identity"

    if (
        not error
        and not truncated
        and accepted_model_ids
        and response_model_id not in accepted_model_ids
    ):
        error = f"unexpected provider model identity: {response_model_id}"

    if not error and not truncated and require_usage:
        usage = result.get("usage")
        completion_tokens = (
            usage.get("completion_tokens", usage.get("output_tokens"))
            if isinstance(usage, dict)
            else None
        )
        if not isinstance(completion_tokens, int) or isinstance(completion_tokens, bool):
            error = "provider response missing required token usage metadata"

    if not error and not truncated and candidate_ids:
        if _parse_ranking_preview(text, candidate_ids) is None:
            error = "complete ranking not found"

    accepted = not truncated and error is None
    retry_once_eligible = bool(
        truncated
        or (
            isinstance(error, str)
            and (
                error in _RETRY_ONCE_RESPONSE_ERRORS
                or error.startswith(_RETRY_ONCE_RESPONSE_ERROR_PREFIXES)
            )
        )
    )
    return truncated, error, accepted, retry_once_eligible


def _consume_chat_stream(stream: Any) -> dict[str, Any]:
    """Losslessly assemble a Chat Completions stream matching upstream ``src/client.py``."""
    text_parts: list[str] = []
    reasoning_parts: list[str] = []
    chunk_count = 0
    usage = None
    response_id = None
    response_model_id = None
    provider_created_at = None
    stop_reason = None
    service_tier = None
    stream_error = None

    try:
        for chunk in stream:
            chunk_count += 1
            response_id = _field(chunk, "id", response_id)
            response_model_id = _field(chunk, "model", response_model_id)
            provider_created_at = _field(chunk, "created", provider_created_at)
            service_tier = _field(chunk, "service_tier", service_tier)
            choices = _field(chunk, "choices", None) or []
            choice = choices[0] if choices else None
            if choice is not None:
                delta = _field(choice, "delta", None)
                content = _field(delta, "content", None)
                reasoning = _field(delta, "reasoning_content", None)
                if content:
                    text_parts.append(str(content))
                if reasoning:
                    reasoning_parts.append(str(reasoning))
                stop_reason = _field(choice, "finish_reason", None) or stop_reason
                usage = _field(choice, "usage", None) or usage
            usage = _field(chunk, "usage", None) or usage
    except Exception as error:  # noqa: BLE001
        if chunk_count == 0:
            raise
        stream_error = f"{type(error).__name__}: {error}"

    usage_json = _jsonable(usage) if usage is not None else None
    has_terminal_finish = isinstance(stop_reason, str) and bool(stop_reason.strip())
    completed = stream_error is None and chunk_count > 0 and has_terminal_finish
    if stream_error is not None:
        incomplete_reason = "stream_interrupted"
        error = stream_error
    elif chunk_count == 0:
        incomplete_reason = "empty_stream"
        error = "stream ended without response chunks"
    elif not has_terminal_finish:
        incomplete_reason = "missing_terminal_finish_reason"
        error = "stream ended without terminal finish_reason"
    else:
        incomplete_reason = None
        error = None

    return {
        "text": "".join(text_parts),
        "reasoning_text": "".join(reasoning_parts) or None,
        "usage": usage_json,
        "response_id": response_id,
        "response_model_id": response_model_id,
        "provider_created_at": provider_created_at,
        "status": "completed" if completed else "incomplete",
        "incomplete_reason": incomplete_reason,
        "stop_reason": stop_reason,
        "service_tier": service_tier,
        "stream_completed": completed,
        "chunk_count": chunk_count,
        "error": error,
        "retryable": error is not None,
    }


def _call_chat_completions_once(
    *,
    api_key: str,
    base_url: str,
    model_id: str,
    system: str,
    user: str,
    max_tokens: int,
    chat_output_token_field: str,
    reasoning_effort: str | None,
    send_reasoning_effort: bool,
    temperature: float | None,
    stream: bool,
    timeout_sec: int,
) -> dict[str, Any]:
    from openai import OpenAI

    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=timeout_sec,
        max_retries=0,
    )
    kwargs: dict[str, Any] = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    kwargs[chat_output_token_field] = max_tokens
    if send_reasoning_effort and reasoning_effort is not None:
        kwargs["reasoning_effort"] = reasoning_effort
    if temperature is not None:
        kwargs["temperature"] = temperature
    if stream:
        kwargs["stream"] = True
        kwargs["stream_options"] = {"include_usage": True}
        return _consume_chat_stream(client.chat.completions.create(**kwargs))

    response = client.chat.completions.create(**kwargs)
    choices = getattr(response, "choices", None) or []
    if not choices:
        return {
            "text": "",
            "reasoning_text": None,
            "usage": _jsonable(getattr(response, "usage", None)),
            "response_id": getattr(response, "id", None),
            "response_model_id": getattr(response, "model", None),
            "provider_created_at": getattr(response, "created", None),
            "status": "incomplete",
            "incomplete_reason": "no_choices",
            "stop_reason": None,
            "service_tier": getattr(response, "service_tier", None),
            "stream_completed": None,
            "chunk_count": 0,
            "error": "chat completion returned no choices",
            "retryable": True,
        }

    choice = choices[0]
    message = choice.message
    usage = getattr(response, "usage", None)
    return {
        "text": message.content or "",
        "reasoning_text": getattr(message, "reasoning_content", None),
        "usage": _jsonable(usage),
        "response_id": getattr(response, "id", None),
        "response_model_id": getattr(response, "model", None),
        "provider_created_at": getattr(response, "created", None),
        "status": "completed",
        "incomplete_reason": None,
        "stop_reason": getattr(choice, "finish_reason", None),
        "service_tier": getattr(response, "service_tier", None),
        "stream_completed": None,
        "chunk_count": 1,
        "error": None,
        "retryable": False,
    }


def _retry_after_seconds(exc: Exception) -> float | None:
    """Return a bounded Retry-After delay exposed by an SDK exception (mirrors upstream)."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    raw = headers.get("retry-after") if headers is not None else None
    if raw is None:
        raw = getattr(exc, "retry_after", None)
    if raw is None:
        return None
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        try:
            target = email.utils.parsedate_to_datetime(str(raw))
        except (TypeError, ValueError, OverflowError):
            return None
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        seconds = (target - datetime.now(timezone.utc)).total_seconds()
    if not math.isfinite(seconds) or seconds <= 0:
        return None
    return min(60.0, seconds)


def _is_retryable_exception(exc: Exception) -> bool:
    """Mirror upstream ``src/client.py:_error_is_retryable`` + fatal-failure guard."""
    message = str(exc)
    if _is_deterministic_failure(error_text=message):
        return False
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    if not isinstance(status_code, int) or isinstance(status_code, bool):
        status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and not isinstance(status_code, bool):
        if status_code in _RETRYABLE_STATUS_CODES or status_code >= 500:
            return True
        return 200 <= status_code < 300

    if isinstance(exc, (ConnectionError, TimeoutError)):
        return True
    return any(
        f"{cls.__module__}.{cls.__name__}" in _TRANSPORT_EXCEPTION_CLASSES
        for cls in type(exc).__mro__
    )


def _extract_usage_counts(
    usage: dict[str, Any] | None,
) -> tuple[int | None, int | None, int | None, int | None]:
    if not isinstance(usage, dict):
        return None, None, None, None
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")

    cached_tokens = None
    prompt_details = usage.get("prompt_tokens_details")
    if isinstance(prompt_details, dict) and isinstance(prompt_details.get("cached_tokens"), int):
        cached_tokens = prompt_details["cached_tokens"]
    elif isinstance(usage.get("prompt_cache_hit_tokens"), int):
        cached_tokens = usage["prompt_cache_hit_tokens"]

    reasoning_tokens = None
    completion_details = usage.get("completion_tokens_details")
    if isinstance(completion_details, dict) and isinstance(
        completion_details.get("reasoning_tokens"), int
    ):
        reasoning_tokens = completion_details["reasoning_tokens"]

    return (
        prompt_tokens if isinstance(prompt_tokens, int) and not isinstance(prompt_tokens, bool) else None,
        cached_tokens if isinstance(cached_tokens, int) and not isinstance(cached_tokens, bool) else None,
        completion_tokens
        if isinstance(completion_tokens, int) and not isinstance(completion_tokens, bool)
        else None,
        reasoning_tokens
        if isinstance(reasoning_tokens, int) and not isinstance(reasoning_tokens, bool)
        else None,
    )


class PgLlmDirectAgent(BaseAgent):
    """Single-turn direct-LLM Harbor agent mirroring ``rohitarorayyc/proteingym-llm``."""

    capabilities = AgentCapabilities(reasoning_effort=True)

    @staticmethod
    def name() -> str:
        return "pg-llm-direct"

    def version(self) -> str:
        return "0.2.0"

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        *,
        model_id: str | None = None,
        api_key_env: str = "DEEPSEEK_API_KEY",
        base_url_env: str = "DEEPSEEK_BASE_URL",
        reasoning_effort: str | None = None,
        send_reasoning_effort: bool | str = True,
        max_tokens: int | str = 65536,
        chat_output_token_field: str = "max_tokens",
        temperature: float | str | None = None,
        stream: bool | str = True,
        timeout_sec: int | str = 900,
        max_retries: int | str = 3,
        retry_response_once: bool | str = True,
        require_usage: bool | str = True,
        accepted_response_model_ids: str | list[str] | None = None,
        strip_model_prefix: bool | str = False,
        **kwargs: Any,
    ) -> None:
        self._api_key_env = _validate_env_name(api_key_env, field="api_key_env")
        self._base_url_env = _validate_env_name(base_url_env, field="base_url_env")
        self._reasoning_effort = (
            reasoning_effort.strip()
            if isinstance(reasoning_effort, str) and reasoning_effort.strip()
            else None
        )
        self._send_reasoning_effort = _parse_bool(
            send_reasoning_effort, field="send_reasoning_effort"
        )
        self._max_tokens = _parse_positive_int(max_tokens, field="max_tokens")
        if chat_output_token_field not in _ALLOWED_TOKEN_FIELDS:
            raise ValueError(
                f"chat_output_token_field must be one of {sorted(_ALLOWED_TOKEN_FIELDS)}, "
                f"got {chat_output_token_field!r}"
            )
        self._chat_output_token_field = chat_output_token_field
        self._temperature = _parse_optional_float(temperature, field="temperature")
        self._stream = _parse_bool(stream, field="stream")
        self._timeout_sec = _parse_positive_int(timeout_sec, field="timeout_sec")
        self._max_retries = _parse_positive_int(max_retries, field="max_retries")
        self._retry_response_once = _parse_bool(
            retry_response_once, field="retry_response_once"
        )
        self._require_usage = _parse_bool(require_usage, field="require_usage")
        self._accepted_response_model_ids = _parse_string_list(
            accepted_response_model_ids, field="accepted_response_model_ids"
        )
        self._strip_model_prefix = _parse_bool(
            strip_model_prefix, field="strip_model_prefix"
        )
        self._explicit_model_id = (
            model_id.strip() if isinstance(model_id, str) and model_id.strip() else None
        )

        effective_model_name = model_name or self._explicit_model_id
        super().__init__(logs_dir=logs_dir, model_name=effective_model_name, **kwargs)

    def _resolve_model_id(self) -> str:
        if self._explicit_model_id:
            return self._explicit_model_id
        if not self.model_name:
            raise ValueError(
                "PgLlmDirectAgent requires model_name (-m) or model_id (--ak model_id=...)"
            )
        if self._strip_model_prefix and "/" in self.model_name:
            return self.model_name.split("/", 1)[1]
        return self.model_name

    def _resolve_endpoint(self) -> tuple[str, str]:
        api_key = (os.environ.get(self._api_key_env) or "").strip()
        if not api_key:
            raise RuntimeError(
                f"Missing API key in environment variable {self._api_key_env!r}"
            )
        base_url = (os.environ.get(self._base_url_env) or "").strip().rstrip("/")
        if not base_url or not (base_url.startswith("https://") or base_url.startswith("http://")):
            raise RuntimeError(
                f"Missing or invalid base URL in environment variable {self._base_url_env!r}"
            )
        return api_key, base_url

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        system_prompt, user_prompt = reconstruct_upstream_messages(instruction)
        candidate_ids = _extract_candidate_ids(user_prompt)
        model_id = self._resolve_model_id()
        accepted_model_ids = self._accepted_response_model_ids or [model_id]
        api_key, base_url = self._resolve_endpoint()

        system_sha256 = hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()
        user_sha256 = hashlib.sha256(user_prompt.encode("utf-8")).hexdigest()
        prompt_digest = combined_prompt_sha256(system_prompt, user_prompt)

        attempts_log: list[dict[str, Any]] = []
        latest_result: dict[str, Any] | None = None
        latest_error: Exception | None = None
        latest_eval: tuple[bool, str | None, bool, bool] = (False, None, False, False)
        response_retry_used = False
        started = time.monotonic()

        for attempt in range(1, self._max_retries + 1):
            t0 = time.monotonic()
            latest_result = None
            latest_error = None
            latest_eval = (False, None, False, False)
            try:
                result = await asyncio.to_thread(
                    _call_chat_completions_once,
                    api_key=api_key,
                    base_url=base_url,
                    model_id=model_id,
                    system=system_prompt,
                    user=user_prompt,
                    max_tokens=self._max_tokens,
                    chat_output_token_field=self._chat_output_token_field,
                    reasoning_effort=self._reasoning_effort,
                    send_reasoning_effort=self._send_reasoning_effort,
                    temperature=self._temperature,
                    stream=self._stream,
                    timeout_sec=self._timeout_sec,
                )
            except Exception as exc:  # noqa: BLE001
                elapsed = round(time.monotonic() - t0, 3)
                retryable = _is_retryable_exception(exc)
                retry_after = _retry_after_seconds(exc)
                attempts_log.append(
                    {
                        "attempt": attempt,
                        "status": "exception",
                        "error_type": type(exc).__name__,
                        "status_code": getattr(exc, "status_code", None),
                        "retryable": retryable,
                        "retry_after_s": retry_after,
                        "elapsed_sec": elapsed,
                    }
                )
                latest_error = exc
                if not retryable or attempt >= self._max_retries:
                    break
                delay = (
                    retry_after
                    if retry_after is not None
                    else min(30.0, (2.0 ** (attempt - 1)) + random.uniform(0.0, 0.5))
                )
                await asyncio.sleep(delay)
                continue

            elapsed = round(time.monotonic() - t0, 3)
            truncated, eval_error, accepted, retry_once_eligible = _evaluate_response(
                result,
                candidate_ids=candidate_ids,
                accepted_model_ids=accepted_model_ids,
                require_usage=self._require_usage,
            )
            deterministic = _is_deterministic_failure(
                error_text=eval_error,
                status=result.get("status"),
                stop_reason=result.get("stop_reason"),
                incomplete_reason=result.get("incomplete_reason"),
            )
            response_retry = bool(
                not accepted
                and self._retry_response_once
                and not response_retry_used
                and retry_once_eligible
                and attempt < self._max_retries
            )
            transport_retry = bool(
                not accepted
                and result.get("retryable")
                and not retry_once_eligible
                and not deterministic
                and attempt < self._max_retries
            )
            attempts_log.append(
                {
                    "attempt": attempt,
                    "status": result.get("status"),
                    "stop_reason": result.get("stop_reason"),
                    "incomplete_reason": result.get("incomplete_reason"),
                    "truncated": truncated,
                    "eval_error": _redact_text(eval_error),
                    "accepted": accepted,
                    "response_retry": response_retry,
                    "transport_retry": transport_retry,
                    "error": _redact_text(result.get("error")),
                    "retryable": result.get("retryable"),
                    "response_id": result.get("response_id"),
                    "response_model_id": result.get("response_model_id"),
                    "chunk_count": result.get("chunk_count"),
                    "text_len": len(result.get("text") or ""),
                    "reasoning_len": len(result.get("reasoning_text") or ""),
                    "usage": result.get("usage"),
                    "elapsed_sec": elapsed,
                }
            )
            latest_result = result
            latest_eval = (truncated, eval_error, accepted, retry_once_eligible)
            if accepted or not (transport_retry or response_retry):
                break
            if response_retry:
                response_retry_used = True
            delay = min(30.0, (2.0 ** (attempt - 1)) + random.uniform(0.0, 0.5))
            await asyncio.sleep(delay)

        total_elapsed = round(time.monotonic() - started, 3)

        trace = {
            "agent": self.name(),
            "agent_version": self.version(),
            "model_requested": model_id,
            "accepted_response_model_ids": accepted_model_ids,
            "api_key_env": self._api_key_env,
            "base_url_env": self._base_url_env,
            "base_url": _sanitize_base_url(base_url),
            "reasoning_effort": self._reasoning_effort if self._send_reasoning_effort else None,
            "max_tokens": self._max_tokens,
            "chat_output_token_field": self._chat_output_token_field,
            "temperature": self._temperature,
            "stream": self._stream,
            "timeout_sec": self._timeout_sec,
            "max_retries": self._max_retries,
            "retry_response_once": self._retry_response_once,
            "require_usage": self._require_usage,
            "prompt_sha256": prompt_digest,
            "system_sha256": system_sha256,
            "user_sha256": user_sha256,
            "total_elapsed_sec": total_elapsed,
            "attempts": attempts_log,
        }

        _atomic_write_text(
            self.logs_dir / "pg_llm_direct_trace.json",
            json.dumps(trace, indent=2) + "\n",
        )

        if latest_result is None:
            assert latest_error is not None
            raise RuntimeError(
                f"PgLlmDirectAgent failed on final attempt ({len(attempts_log)} total): "
                f"{type(latest_error).__name__}: {_redact_text(str(latest_error))}"
            ) from latest_error

        truncated, eval_error, accepted, _retry_once = latest_eval
        prompt_tokens, cached_tokens, completion_tokens, reasoning_tokens = _extract_usage_counts(
            latest_result.get("usage")
        )
        context.n_input_tokens = prompt_tokens
        context.n_cache_tokens = cached_tokens
        context.n_output_tokens = completion_tokens
        context.metadata = {
            "model_requested": model_id,
            "response_model_id": latest_result.get("response_model_id"),
            "response_id": latest_result.get("response_id"),
            "stop_reason": latest_result.get("stop_reason"),
            "truncated": truncated,
            "eval_error": _redact_text(eval_error),
            "accepted": accepted,
            "reasoning_effort": self._reasoning_effort if self._send_reasoning_effort else None,
            "max_tokens": self._max_tokens,
            "reasoning_tokens": reasoning_tokens,
            "stream": self._stream,
            "attempts": len(attempts_log),
            "prompt_sha256": prompt_digest,
            "system_sha256": system_sha256,
            "user_sha256": user_sha256,
            "elapsed_sec": total_elapsed,
        }

        reasoning_text = latest_result.get("reasoning_text")
        if reasoning_text:
            _atomic_write_text(self.logs_dir / "reasoning.txt", reasoning_text)

        # Match upstream acceptance strictly:
        # - Accepted complete responses are uploaded for scoring.
        # - Clean terminal responses that failed only ranking parsing are uploaded so the
        #   verifier deterministically records status="invalid_answer", parsed=False, rho=None
        #   (identical to upstream parsed=False, spearman=None).
        # - Truncated, non-terminal (e.g. content_filter), wrong-model, missing-usage,
        #   or empty/stream-errored responses are NEVER uploaded so Harbor can never score
        #   a response that upstream rejects.
        if not accepted and eval_error != "complete ranking not found":
            reason = "truncated at output token limit" if truncated else (eval_error or "rejected response")
            raise RuntimeError(
                f"PgLlmDirectAgent rejected final response after {len(attempts_log)} attempt(s): {reason}"
            )

        response_text = latest_result.get("text") or ""
        answer_path = self.logs_dir / "answer.json"
        _atomic_write_text(answer_path, response_text)
        await environment.upload_file(answer_path, "/app/answer.json")
