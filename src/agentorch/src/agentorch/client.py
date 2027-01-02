"""Host-only transport for matched AgentOrch Global requests."""

import json
import os
import time
import urllib.error
import urllib.request
from hashlib import sha256
from urllib.parse import urlsplit


class ProviderError(RuntimeError):
    """The model request could not produce a usable transport response."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GlobalClient:
    temperature = 0.0
    max_completion_tokens = 4096

    def __init__(self, model: str) -> None:
        base = os.environ.get("AGENTORCH_API_BASE", "").rstrip("/")
        key = os.environ.get("AGENTORCH_API_KEY")
        if not base or not key or not model:
            raise ValueError(
                "Set AGENTORCH_API_BASE, AGENTORCH_API_KEY, and the approved model ID"
            )
        host = urlsplit(base)
        if (
            (
                host.scheme != "https"
                and host.hostname not in {"localhost", "127.0.0.1", "::1"}
            )
            or not host.hostname
            or host.username
            or host.password
            or host.query
            or host.fragment
        ):
            raise ValueError(
                "Use the provider's HTTPS API root without credentials or query parameters"
            )
        self.model = model
        self.expected_model = os.environ.get("AGENTORCH_SERVED_MODEL", model)
        self.reasoning_effort = os.environ.get("AGENTORCH_REASONING_EFFORT")
        self.url = base + "/chat/completions"
        self.key = key
        self.opener = urllib.request.build_opener(NoRedirect())
        self.calls = 0
        self.total_tokens = 0
        self.records: list[dict] = []

    def request_body(self, system: str, messages: list[dict[str, str]]) -> dict:
        body = {
            "model": self.model,
            "max_completion_tokens": self.max_completion_tokens,
            "temperature": self.temperature,
            "messages": [{"role": "system", "content": system}, *messages],
        }
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        return body

    def complete(self, system: str, messages: list[dict[str, str]]) -> str:
        data = json.dumps(self.request_body(system, messages)).encode("utf-8")
        request_hash = sha256(data).hexdigest()
        request = urllib.request.Request(
            self.url,
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.key}",
            },
        )
        deadline = time.monotonic() + 540
        for attempt in range(1, 6):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ProviderError(
                    "AgentOrch request reached the overall retry deadline"
                )
            self.calls += 1
            record = {
                "attempt": attempt,
                "request_sha256": request_hash,
                "requested_model": self.model,
            }
            self.records.append(record)
            try:
                with self.opener.open(request, timeout=min(300, remaining)) as response:
                    payload = json.load(response)
            except urllib.error.HTTPError as exc:
                record.update(status="http_error", http_status=exc.code)
                retry = exc.code in {429, 500, 502, 503, 504}
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                record.update(status="transport_error", failure_type=type(exc).__name__)
                retry = True
            else:
                return self._read_completion(payload, record)
            if not retry or attempt == 5:
                failure = record.get("http_status") or record["failure_type"]
                raise ProviderError(f"AgentOrch request failed ({failure})")
            time.sleep(max(0, min(2 ** (attempt - 1), 20, deadline - time.monotonic())))
        raise AssertionError("Request retry loop did not terminate")

    def _read_completion(self, payload: object, record: dict) -> str:
        try:
            choice = payload["choices"][0]
            content = choice["message"]["content"]
            returned_model = payload["model"]
        except (KeyError, IndexError, TypeError):
            record["status"] = "invalid_response"
            raise ProviderError("Provider did not return a chat completion") from None
        usage = payload.get("usage")
        if usage is not None and not isinstance(usage, dict):
            record["status"] = "invalid_response"
            raise ProviderError("Provider returned invalid token usage")
        record.update(
            status="ok",
            served_model=returned_model,
            finish_reason=choice.get("finish_reason"),
            usage={k: v for k, v in (usage or {}).items() if type(v) is int},
        )
        self.total_tokens += record["usage"].get("total_tokens", 0)
        if returned_model != self.expected_model:
            record["status"] = "wrong_model"
            raise ProviderError("Provider returned a different model revision")
        if isinstance(content, str):
            return content.strip()
        if content is None and (
            choice["message"].get("refusal")
            or choice.get("finish_reason") == "content_filter"
        ):
            return ""
        record["status"] = "invalid_response"
        raise ProviderError("Provider did not return text or an explicit refusal")
