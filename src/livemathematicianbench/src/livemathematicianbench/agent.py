"""Single-turn bridge loaded by the external Harbor runtime."""

import asyncio
import hashlib

import openai
from harbor.agents.base import BaseAgent
from harbor.agents.computer_1.runtime import RuntimeRequestError
from harbor.agents.installed.base import (
    AgentAuthenticationError,
    AgentSafetyRefusalError,
    ApiUsageLimitError,
    ModelNotFoundError,
    OutputTokenExceededError,
    UnknownApiError,
)
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.error_policy import ERROR_POLICIES
from harbor.trial.errors import AgentTimeoutError

from .single_turn import (
    ConfigurationError,
    completion_options,
    make_client,
    request_for,
    request_hash,
)


class SingleTurnAgent(BaseAgent):
    def __init__(self, *args, profile: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.profile = profile

    @staticmethod
    def name() -> str:
        return "lmb-single-turn"

    def version(self) -> str:
        return "0.2.1"

    async def setup(self, environment: BaseEnvironment) -> None:
        # No software, tools or credentials are installed in the agent container.
        pass

    def complete(self, request: dict) -> tuple[str | None, dict]:
        options = completion_options(self.profile)
        client = make_client(self.profile) if self.profile else make_client()
        with client:
            response = client.chat.completions.create(**request, **options)
        choices = getattr(response, "choices", None)
        if not isinstance(choices, list) or not choices:
            raise UnknownApiError("Provider returned no completion")
        choice = choices[0]
        finish = getattr(choice, "finish_reason", None)
        message = getattr(choice, "message", None)
        if finish not in ("stop", "length", "content_filter"):
            raise UnknownApiError("Provider did not finish a text completion")
        text = getattr(message, "content", None)
        if finish == "content_filter" or getattr(message, "refusal", None):
            text = None
        elif not isinstance(text, str) and not (
            finish == "length" and message is not None and text is None
        ):
            raise UnknownApiError("Provider returned invalid message content")
        usage = getattr(response, "usage", None)
        extra_body = options.pop("extra_body", {})
        return text, {
            "profile": self.profile,
            "wire_sha256": request_hash({**request, **options, **extra_body}),
            "served_model": getattr(response, "model", None),
            "finish_reason": finish,
            "input_tokens": getattr(usage, "prompt_tokens", None),
            "output_tokens": getattr(usage, "completion_tokens", None),
        }

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        if not self.model_name or not self.model_name.strip():
            raise ModelNotFoundError("Specify the model with -m")
        try:
            request = request_for(instruction, self.model_name)
            answer, metadata = await asyncio.to_thread(self.complete, request)
        except ConfigurationError as exc:
            # Harbor excludes this pre-inference failure from grading and metrics.
            raise AgentAuthenticationError(str(exc)) from exc
        except openai.APITimeoutError:
            # Keep the one-attempt time budget used for the comparison.
            raise AgentTimeoutError("Single-turn request timed out") from None
        except openai.OpenAIError as exc:
            if getattr(exc, "status_code", None) == 402:
                raise ApiUsageLimitError("Provider credit limit reached") from None
            if isinstance(exc, openai.ContentFilterFinishReasonError) or getattr(
                exc, "code", None
            ) in ("content_filter", "content_policy_violation"):
                raise AgentSafetyRefusalError(
                    "Provider filtered the response"
                ) from None
            # Harbor looks up exact exception names, not their parent classes.
            if type(exc).__name__ in ERROR_POLICIES:
                raise
            raise UnknownApiError(f"Completion failed ({type(exc).__name__})") from None
        context.n_input_tokens = metadata.get("input_tokens")
        context.n_output_tokens = metadata.get("output_tokens")
        context.metadata = {
            **metadata,
            "request_sha256": request_hash(request),
        }
        if answer is None:
            if metadata["finish_reason"] == "length":
                raise OutputTokenExceededError("Generation exhausted the output budget")
            raise AgentSafetyRefusalError("Provider refused the request")
        try:
            data = answer.encode("utf-8")
        except UnicodeEncodeError:
            raise UnknownApiError("Provider returned invalid Unicode") from None
        context.metadata["answer_sha256"] = hashlib.sha256(data).hexdigest()
        response = self.logs_dir / "answer.txt"
        try:
            response.write_bytes(data)
            await environment.upload_file(response, "/logs/artifacts/answer.txt")
        except Exception as exc:  # noqa: BLE001 - upload errors vary by backend
            raise RuntimeRequestError("deliver answer", 0, type(exc).__name__) from None
