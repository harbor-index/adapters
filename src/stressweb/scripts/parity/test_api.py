"""OpenAI-compatible client and shared parity-trial watchdog."""

import asyncio
import json
import math
import os
import re
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen

# A Harbor process may run several agents concurrently. The pinned policy's
# call_openai signature has no argument for the current trial or action index.
_active = ContextVar("stressweb_trial")


def _seconds(name, default):
    value = float(os.getenv(name, default))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite positive timeout in seconds")
    return value


def _now():
    return datetime.now(UTC).isoformat()


def _identifier(value):
    # Only identifiers may cross from the provider response into public logs.
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._+:/-]{1,200}", value):
        key = os.getenv("STRESSWEB_MODEL_API_KEY")
        if not (key and key in value):
            return value
    return None


def _usage(value):
    if not isinstance(value, dict):
        return None
    counts = (
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "prompt_cache_hit_tokens",
        "prompt_cache_miss_tokens",
    )
    return {name: value[name] for name in counts if type(value.get(name)) is int}


class Trial:
    def __init__(self, policy, model, directory, side):
        self.policy = policy
        self.directory = Path(directory)
        self.http_timeout = _seconds("STRESSWEB_HTTP_TIMEOUT_SEC", 120)
        self.timeout = _seconds("STRESSWEB_TRIAL_TIMEOUT_SEC", 2400)
        self.expected = os.getenv("STRESSWEB_EXPECTED_MODEL")
        if not _identifier(model) or (self.expected is not None and not _identifier(self.expected)):
            raise ValueError("Invalid requested or expected model identifier")
        self.failure = None
        self.record = {
            "side": side,
            "requested_model": model,
            "expected_model": self.expected,
            "http_timeout_sec": self.http_timeout,
            "trial_timeout_sec": self.timeout,
            "calls": 0,
            "status": "running",
        }

    @asynccontextmanager
    async def watch(self):
        """Cover policy execution on both sides, excluding provisioning and grading."""
        summary = self.directory / "trial.json"
        self.record["started_at"] = _now()
        # Never mix calls from a previous attempt into this trial.
        with summary.open("x") as out:
            json.dump(self.record, out)
        self.calls = self.directory / "model_calls.jsonl"
        self.calls.touch(exist_ok=False)
        self.deadline = asyncio.get_running_loop().time() + self.timeout
        token = _active.set(self)
        status = "invalid"
        try:
            async with asyncio.timeout_at(self.deadline):
                yield self.record
                if self.failure:
                    raise RuntimeError(self.failure)
                if asyncio.get_running_loop().time() >= self.deadline:
                    raise TimeoutError("Parity trial exceeded its deadline")
            status = "completed"
        except TimeoutError:
            status = "timeout"
            raise
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        finally:
            _active.reset(token)
            self.record.setdefault("steps", self.policy.current_step)
            self.record.update(status=status, ended_at=_now())
            summary.write_text(json.dumps(self.record, indent=2) + "\n")


def _request(messages, model, max_tokens, timeout):
    endpoint = os.environ["STRESSWEB_MODEL_BASE_URL"].rstrip("/") + "/chat/completions"
    body = json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens}).encode()
    req = Request(
        endpoint,
        data=body,
        headers={
            "Authorization": "Bearer " + os.environ["STRESSWEB_MODEL_API_KEY"],
            "Content-Type": "application/json",
        },
    )
    with urlopen(req, timeout=timeout) as response:
        return json.load(response)


async def call_openai(messages, model, max_tokens):
    trial = _active.get()
    # Retrying cannot repair a pin violation or a missing call record.
    if trial.failure:
        raise RuntimeError(trial.failure)
    timeout = min(trial.http_timeout, trial.deadline - asyncio.get_running_loop().time())
    if timeout <= 0:
        raise TimeoutError("Parity trial exceeded its deadline")
    trial.record["calls"] += 1
    call = {
        "call": trial.record["calls"],
        "step": trial.policy.current_step + 1,
        "started_at": _now(),
        "http_timeout_sec": timeout,
        "requested_model": _identifier(model),
        "returned_model": None,
        "response_id": None,
        "usage": None,
        "status": "error",
    }
    try:
        # The upstream policy awaits this shim so the trial watchdog remains
        # active even while the provider is reading a large image request.
        result = await asyncio.to_thread(_request, messages, model, max_tokens, timeout)
        returned = _identifier(result.get("model"))
        call.update(
            returned_model=returned,
            response_id=_identifier(result.get("id")),
            usage=_usage(result.get("usage")),
        )
        if trial.expected is not None and returned != trial.expected:
            call["status"] = "model_mismatch"
            trial.failure = "Returned model does not match STRESSWEB_EXPECTED_MODEL"
            raise RuntimeError(trial.failure)
        text = result["choices"][0]["message"]["content"]
        if not isinstance(text, str):
            raise TypeError("Expected text in chat-completions format")
        call["status"] = "ok"
        return text
    except asyncio.CancelledError:
        call["status"] = "cancelled"
        raise
    except TimeoutError:
        call["status"] = "timeout"
        raise TimeoutError("Model request timed out") from None
    except (
        AttributeError,
        HTTPException,
        LookupError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
    ):
        # The policy includes exception strings in FAIL actions and logs.
        raise RuntimeError(trial.failure or "Model request failed") from None
    finally:
        call["ended_at"] = _now()
        try:
            with trial.calls.open("a") as out:
                out.write(json.dumps(call) + "\n")
        except (OSError, TypeError, ValueError):
            # Upstream retries model exceptions. A write or flush failure must
            # invalidate the whole trial, even if the next append would succeed.
            trial.failure = "Failed to persist model call metadata"
            raise RuntimeError(trial.failure) from None
