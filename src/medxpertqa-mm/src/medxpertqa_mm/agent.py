"""Harbor agent that answers one MedXpertQA-MM question the way the original harness does.

MedXpertQA is not an agentic benchmark: upstream sends the question and its images to a
chat-completion API in two turns (zero-shot CoT) and extracts the option letter from the
second response. This agent reproduces those two requests (see ``llm_request.py``) and
writes the second response to ``/app/answer.txt``, where the task verifier applies the
original answer extraction.

Usage (from the repository root)::

    export OPENAI_API_KEY=...            # and OPENAI_BASE_URL for another endpoint
    PYTHONPATH=src/medxpertqa-mm/src harbor run -p datasets/medxpertqa-mm-parity \
        -a medxpertqa_mm.agent:MedXpertQALLMAgent -m <model id> --max-retries 2

Check the key, the model and image forwarding first with
``python -m medxpertqa_mm.preflight --model <model id>``.

Agent kwargs (``--ak key=value``):
    api_base             OpenAI-compatible base URL (default: $OPENAI_BASE_URL or
                         https://api.openai.com/v1)
    api_key_env          environment variable holding the API key (default: OPENAI_API_KEY)
    temperature          sampling temperature (default: 0.0, as upstream's run.sh)
    request_timeout_sec  time allowed for one request (default: 600, the openai SDK default)
    drop_params          comma-separated request fields to omit, e.g. "logprobs,seed"
    token_param          send the token limit under this name instead
                         (max_tokens or max_completion_tokens)
    max_tokens           token limit (default: upstream's 2048, or 8192 for the model names
                         upstream treats as reasoning models)

The model sees the question and the images and nothing else: no tools, no shell.

Retries mirror the original harness. One upstream attempt is one call of the openai
client (openai-python 1.65.1), which itself re-sends a request up to twice on connection
errors, timeouts, 408, 409, 429 and 5xx, with its backoff; ``APIAgent.get_response``
makes up to 10 such attempts, 1 s apart. So each of the two stages may send up to 30 HTTP
requests on both sides, each limited to 600 s (5 s to connect).

Failures:

* A provider refusal (``content_filter`` or ``bad_response_status_code`` in the error) is
  answered with upstream's "No answer provided: ..." string and scored as incorrect, as
  upstream does.
* A request that still fails after the 10 attempts raises Harbor's ``ApiError``. If it
  was the first request, the second one is still sent first, with "No answer provided."
  as the rationale, exactly as upstream does, and its result is discarded. Harbor
  retries the trial (``--max-retries``) and, if it keeps failing, records the exception
  without a valid reward, so the question is not counted as a wrong answer. Upstream
  would record "No answer provided." and continue; the parity driver on the original side
  re-runs such questions the same number of times and reports the ones that remain.
* A missing or rejected API key raises ``AgentAuthenticationError`` and an unknown model
  ``ModelNotFoundError``; Harbor neither retries nor grades those trials.

The per-stage model IDs returned by the endpoint are recorded next to the requested ID
(``served_models`` in the trial metadata and in ``conversation.json``), with a flag when
the two stages were served by different models.
"""

from __future__ import annotations

import asyncio
import json
import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trajectories.agent import Agent as AtifAgent
from harbor.models.trajectories.final_metrics import FinalMetrics
from harbor.models.trajectories.metrics import Metrics
from harbor.models.trajectories.step import Step
from harbor.models.trajectories.trajectory import Trajectory
from harbor.utils.trajectory_utils import format_trajectory_json

from .llm_request import (
    ANSWER_PATH_IN_ENV,
    IMAGE_DIR_IN_ENV,
    NO_ANSWER,
    NO_ANSWER_BAD_RESPONSE,
    NO_ANSWER_CONTENT_FILTER,
    UPSTREAM_ATTEMPTS,
    UPSTREAM_TEMPERATURE,
    build_payload,
    cot_trigger,
    first_turn_messages,
    parse_instruction,
    second_turn_messages,
    uses_reasoning_branch,
)

try:  # Harbor's own error types select its retry and grading policy by class name.
    from harbor.agents.installed.base import (
        AgentAuthenticationError,
        ApiError,
        ModelNotFoundError,
    )
except ImportError:  # pragma: no cover - older Harbor without these classes

    class ApiError(RuntimeError):  # type: ignore[no-redef]
        """A model request kept failing (transport error, timeout or API error)."""

    class AgentAuthenticationError(RuntimeError):  # type: ignore[no-redef]
        """The API key is missing or was rejected."""

    class ModelNotFoundError(RuntimeError):  # type: ignore[no-redef]
        """The endpoint does not serve the requested model."""


DEFAULT_API_BASE = "https://api.openai.com/v1"
DEFAULT_API_KEY_ENV = "OPENAI_API_KEY"
# openai-python 1.65.1 defaults (the client version the original harness pins).
DEFAULT_REQUEST_TIMEOUT_SEC = 600.0
SDK_CONNECT_TIMEOUT_SEC = 5.0
SDK_MAX_RETRIES = 2
SDK_INITIAL_RETRY_DELAY = 0.5
SDK_MAX_RETRY_DELAY = 8.0

STAGES = ("rationale", "answer")


def sdk_should_retry(response: httpx.Response) -> bool:
    """``openai._base_client.BaseClient._should_retry``."""
    header = response.headers.get("x-should-retry")
    if header == "true":
        return True
    if header == "false":
        return False
    return response.status_code in (408, 409, 429) or response.status_code >= 500


def sdk_retry_delay(retries_done: int, headers: httpx.Headers | None = None) -> float:
    """``openai._base_client.BaseClient._calculate_retry_timeout``."""
    if headers is not None:
        try:
            if headers.get("retry-after-ms") is not None:
                retry_after = float(headers["retry-after-ms"]) / 1000
            else:
                retry_after = float(headers.get("retry-after", ""))
            if 0 < retry_after <= 60:
                return retry_after
        except ValueError:
            pass
    delay = min(SDK_INITIAL_RETRY_DELAY * 2.0**retries_done, SDK_MAX_RETRY_DELAY)
    return delay * (1 - 0.25 * random.random())


def served_model_summary(requested: str, served: list[str | None]) -> dict[str, Any]:
    """Requested model ID, the ID each stage was served by, and whether they differ."""
    by_stage = dict(zip(STAGES, served))
    distinct = {model for model in served if model}
    return {
        "requested_model": requested,
        "served_models": by_stage,
        "served_model_mismatch": len(distinct) > 1,
    }


def _redact_images(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Copy of ``messages`` without the base64 image payloads, for the logs."""
    redacted = []
    for message in messages:
        content = message["content"]
        if isinstance(content, list):
            content = [
                part
                if part.get("type") != "image_url"
                else {
                    "type": "image_url",
                    "image_url": {"url": "<base64 image omitted>"},
                }
                for part in content
            ]
        redacted.append({**message, "content": content})
    return redacted


class MedXpertQALLMAgent(BaseAgent):
    """Two-request agent mirroring MedXpertQA's ``zero_shot_cot`` with ``APIAgent``."""

    capabilities = AgentCapabilities(atif=True)

    @staticmethod
    def name() -> str:
        return "medxpertqa-llm"

    def version(self) -> str | None:
        return "0.1.0"

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        *,
        api_base: str | None = None,
        api_key_env: str | None = None,
        temperature: float | str = UPSTREAM_TEMPERATURE,
        request_timeout_sec: float | str = DEFAULT_REQUEST_TIMEOUT_SEC,
        drop_params: str | None = None,
        token_param: str | None = None,
        max_tokens: int | str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        **kwargs: Any,
    ):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        self._transport = transport  # tests only
        if not model_name:
            raise ValueError("MedXpertQALLMAgent requires a model (-m <model id>)")
        # Accept the LiteLLM-style "openai/<id>" as well as the bare id.
        self._model_id = model_name.removeprefix("openai/")
        self._api_base = api_base
        self._api_key_env = api_key_env or DEFAULT_API_KEY_ENV
        self._temperature = float(temperature)
        self._request_timeout_sec = float(request_timeout_sec)
        self._drop_params = tuple(
            p.strip() for p in (drop_params or "").split(",") if p.strip()
        )
        if token_param not in (None, "", "max_tokens", "max_completion_tokens"):
            raise ValueError("token_param must be max_tokens or max_completion_tokens")
        self._token_param = token_param or None
        self._max_tokens = int(max_tokens) if max_tokens else None

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    # -- request -----------------------------------------------------------------

    def _resolved_api_base(self) -> str:
        base = self._api_base or self._get_env("OPENAI_BASE_URL") or DEFAULT_API_BASE
        return base.rstrip("/")

    def _api_key(self) -> str:
        api_key = self._get_env(self._api_key_env)
        if not api_key:
            raise AgentAuthenticationError(
                f"API key required: set {self._api_key_env} "
                "(or pass --ak api_key_env=<VAR>)"
            )
        return api_key

    async def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        """One upstream attempt: the openai client's request with its own retries."""
        headers = {
            "Authorization": f"Bearer {self._api_key()}",
            "Content-Type": "application/json",
        }
        timeout = httpx.Timeout(
            self._request_timeout_sec, connect=SDK_CONNECT_TIMEOUT_SEC
        )
        url = f"{self._resolved_api_base()}/chat/completions"
        for retries_done in range(SDK_MAX_RETRIES + 1):
            can_retry = retries_done < SDK_MAX_RETRIES
            try:
                async with httpx.AsyncClient(
                    timeout=timeout, transport=self._transport
                ) as client:
                    response = await client.post(url, headers=headers, json=payload)
            except httpx.TransportError:  # includes timeouts and connection errors
                if not can_retry:
                    raise
                await asyncio.sleep(sdk_retry_delay(retries_done))
                continue
            if response.status_code == 200:
                return response.json()
            if can_retry and sdk_should_retry(response):
                await asyncio.sleep(sdk_retry_delay(retries_done, response.headers))
                continue
            detail = f"API error {response.status_code}: {response.text[:2000]}"
            if response.status_code in (401, 403):
                raise AgentAuthenticationError(detail)
            if response.status_code == 404:
                raise ModelNotFoundError(detail)
            raise ApiError(detail)
        raise AssertionError("unreachable")  # pragma: no cover

    async def _get_response(
        self, messages: list[dict[str, Any]], raw_log: list[dict[str, Any]]
    ) -> tuple[str, dict[str, Any], str | None]:
        """``APIAgent.get_response``: up to 10 attempts, 1 s apart.

        Returns the stripped text, the usage block and the model ID the endpoint reported.
        """
        payload = build_payload(
            self._model_id,
            messages,
            temperature=self._temperature,
            drop_params=self._drop_params,
            token_param=self._token_param,
            max_tokens=self._max_tokens,
        )
        reasoning_branch = uses_reasoning_branch(self._model_id)
        last_error: Exception | None = None
        for _ in range(UPSTREAM_ATTEMPTS):
            try:
                data = await self._post(payload)
                content = data["choices"][0]["message"]["content"]
                if not isinstance(content, str):
                    raise ApiError(
                        f"Response has no text content: {json.dumps(data)[:1000]}"
                    )
                raw_log.append(
                    {
                        **data,
                        "choices": [
                            {k: v for k, v in choice.items() if k != "logprobs"}
                            for choice in data["choices"]
                        ],
                    }
                )
                return content.strip(), data.get("usage") or {}, data.get("model")
            except (AgentAuthenticationError, ModelNotFoundError):
                raise  # retrying cannot help
            except (
                ApiError,
                httpx.HTTPError,
                KeyError,
                IndexError,
                TypeError,
                ValueError,
            ) as exc:
                last_error = exc
                text = str(exc)
                if not reasoning_branch and "bad_response_status_code" in text:
                    raw_log.append({"error": text})
                    return NO_ANSWER_BAD_RESPONSE, {}, None
                if not reasoning_branch and "content_filter" in text:
                    raw_log.append({"error": text})
                    return NO_ANSWER_CONTENT_FILTER, {}, None
                await asyncio.sleep(1)
        raise ApiError(
            f"Request failed {UPSTREAM_ATTEMPTS} times: "
            f"{type(last_error).__name__}: {last_error}"
        )

    # -- task inputs and outputs -------------------------------------------------

    async def _read_images(
        self, environment: BaseEnvironment, image_names: list[str]
    ) -> list[bytes]:
        host_dir = self.logs_dir / "images"
        host_dir.mkdir(parents=True, exist_ok=True)
        images = []
        for name in image_names:
            target = host_dir / name
            await environment.download_file(f"{IMAGE_DIR_IN_ENV}/{name}", target)
            images.append(target.read_bytes())
            target.unlink()  # the image is part of the task; no need to keep a copy
        host_dir.rmdir()
        return images

    async def _write_answer(self, environment: BaseEnvironment, answer: str) -> None:
        host_path = self.logs_dir / "answer.txt"
        host_path.write_bytes(answer.encode("utf-8", errors="replace"))
        await environment.upload_file(
            source_path=host_path, target_path=ANSWER_PATH_IN_ENV
        )

    def _write_trajectory(
        self,
        turns: list[tuple[str, str, str, dict[str, Any]]],
        totals: dict[str, int],
    ) -> None:
        try:
            steps = []
            for user_text, timestamp, response, usage in turns:
                steps.append(
                    Step(
                        step_id=len(steps) + 1,
                        timestamp=timestamp,
                        source="user",
                        message=user_text,
                    )
                )
                steps.append(
                    Step(
                        step_id=len(steps) + 1,
                        timestamp=timestamp,
                        source="agent",
                        model_name=self._model_id,
                        message=response,
                        metrics=Metrics(
                            prompt_tokens=usage.get("prompt_tokens"),
                            completion_tokens=usage.get("completion_tokens"),
                        ),
                    )
                )
            trajectory = Trajectory(
                session_id=self.session_id,
                agent=AtifAgent(
                    name=self.name(),
                    version=self.version() or "unknown",
                    model_name=self._model_id,
                ),
                steps=steps,
                final_metrics=FinalMetrics(
                    total_prompt_tokens=totals["prompt_tokens"],
                    total_completion_tokens=totals["completion_tokens"],
                    total_steps=len(steps),
                ),
            )
            (self.logs_dir / "trajectory.json").write_text(
                format_trajectory_json(trajectory.to_json_dict()), encoding="utf-8"
            )
        except (ValueError, TypeError, OSError) as exc:
            # The trajectory is for inspection only; never fail a run over it.
            self.logger.warning("Failed to write trajectory.json: %s", exc)

    # -- run ---------------------------------------------------------------------

    def _write_conversation_log(
        self,
        messages: list[dict[str, Any]],
        raw_responses: list[dict[str, Any]],
        served: list[str | None],
        error: str | None = None,
    ) -> None:
        log = {
            "url": f"{self._resolved_api_base()}/chat/completions",
            "request_parameters": {
                k: v
                for k, v in build_payload(
                    self._model_id,
                    [],
                    temperature=self._temperature,
                    drop_params=self._drop_params,
                    token_param=self._token_param,
                    max_tokens=self._max_tokens,
                ).items()
                if k != "messages"
            },
            **served_model_summary(self._model_id, served),
            "messages": _redact_images(messages),
            "raw_responses": raw_responses,
        }
        if error:
            log["error"] = error
        (self.logs_dir / "conversation.json").write_text(
            json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        task = parse_instruction(instruction)
        self._api_key()  # fail before any work if the key is missing
        images = await self._read_images(environment, task.image_names)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        raw_responses: list[dict[str, Any]] = []
        served: list[str | None] = []
        messages = first_turn_messages(task.prompt, images)

        try:
            # Stage 1: question + images, "Let's think step by step."
            started = datetime.now(UTC).isoformat()
            stage_1_error: ApiError | None = None
            try:
                rationale, usage_1, model_1 = await self._get_response(
                    messages, raw_responses
                )
            except ApiError as exc:
                # Upstream records "No answer provided." and still sends the second
                # turn. Do the same, so both sides put the same load on the endpoint,
                # then fail the trial: its answer would rest on a missing rationale.
                stage_1_error = exc
                rationale, usage_1, model_1 = NO_ANSWER, {}, None
            served.append(model_1)

            # Stage 2: "Therefore, among A through E, the answer is"
            trigger = cot_trigger(self._model_id, task.start, task.end)
            messages = second_turn_messages(messages, rationale, trigger)
            middle = datetime.now(UTC).isoformat()
            try:
                answer, usage_2, model_2 = await self._get_response(
                    messages, raw_responses
                )
            except ApiError:
                if stage_1_error is None:
                    raise
                raise stage_1_error from None
            served.append(model_2)
            if stage_1_error is not None:
                raise stage_1_error
        except Exception as exc:
            # Keep what was sent and received so a failed trial can be diagnosed.
            self._write_conversation_log(
                messages, raw_responses, served, error=f"{type(exc).__name__}: {exc}"
            )
            raise

        await self._write_answer(environment, answer)
        self._write_conversation_log(
            [*messages, {"role": "assistant", "content": answer}], raw_responses, served
        )

        identity = served_model_summary(self._model_id, served)
        if identity["served_model_mismatch"]:
            self.logger.warning(
                "The two stages were served by different models: %s (requested %s)",
                identity["served_models"],
                self._model_id,
            )

        totals = {
            key: (usage_1.get(key) or 0) + (usage_2.get(key) or 0)
            for key in ("prompt_tokens", "completion_tokens")
        }
        context.n_input_tokens = totals["prompt_tokens"]
        context.n_output_tokens = totals["completion_tokens"]
        context.metadata = {
            **identity,
            "n_images": len(images),
            "rationale_chars": len(rationale),
            "answer": answer[:200],
        }
        self._write_trajectory(
            [
                (task.prompt, started, rationale, usage_1),
                (trigger, middle, answer, usage_2),
            ],
            totals,
        )
