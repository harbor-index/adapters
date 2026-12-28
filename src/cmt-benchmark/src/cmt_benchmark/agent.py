"""Host-side single-turn agent loaded by Harbor."""

import hashlib
from typing import Literal

import openai
from harbor.agents.base import BaseAgent
from harbor.agents.computer_1.runtime import RuntimeRequestError
from harbor.agents.installed.base import (
    AgentAuthenticationError,
    AgentSafetyRefusalError,
    ApiError,
    ModelNotFoundError,
    OutputTokenExceededError,
)
from harbor.agents.options import AgentOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.trial.error_policy import ERROR_POLICIES

from .single_turn import (
    ConfigurationError,
    completion_options,
    make_client,
    request_for,
    request_hash,
)


class CMTOptions(AgentOptions):
    profile: Literal["deepinfra-fp8"] | None = None


class CMTAgent(BaseAgent):
    options_model = CMTOptions

    @staticmethod
    def name() -> str:
        return "cmt-single-turn"

    def version(self) -> str:
        return "0.1.1"

    async def setup(self, environment: BaseEnvironment) -> None:
        """No tools or credentials are installed in the task container."""

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        if not self.model_name or not self.model_name.strip():
            raise ModelNotFoundError("Specify a model with -m")
        profile = self.options.profile
        try:
            request = request_for(instruction, self.model_name)
            options = completion_options(profile)
            client = make_client(profile)
            async with client:
                response = await client.chat.completions.create(**request, **options)
        except ConfigurationError as exc:
            # Harbor excludes these pre-inference failures from grading and retries.
            raise AgentAuthenticationError(str(exc)) from exc
        except (openai.AuthenticationError, openai.PermissionDeniedError):
            # Some authentication responses echo parts of the supplied key.
            raise AgentAuthenticationError(
                "Provider denied access to the model"
            ) from None
        except openai.OpenAIError as exc:
            if isinstance(exc, openai.ContentFilterFinishReasonError) or getattr(
                exc, "code", None
            ) in ("content_filter", "content_policy_violation"):
                raise AgentSafetyRefusalError(
                    "Provider filtered the response"
                ) from None
            # Harbor dispatches by exact class name, so APITimeoutError does
            # not inherit the policy of its APIConnectionError parent.
            if type(exc).__name__ in ERROR_POLICIES:
                raise
            raise ApiError(f"Completion failed ({type(exc).__name__})") from None

        choices = getattr(response, "choices", None)
        if not isinstance(choices, list) or not choices:
            raise ApiError("Provider returned no completion")
        choice = choices[0]
        finish_reason = getattr(choice, "finish_reason", None)
        if not isinstance(finish_reason, str) or not finish_reason:
            raise ApiError("Provider omitted the completion finish reason")
        if finish_reason == "error":
            raise ApiError("Provider reported a failed generation")
        # A generation can exhaust its output budget before producing answer
        # bytes. Keep the request and usage evidence even for that scored miss.
        usage = getattr(response, "usage", None)
        if usage:
            context.n_input_tokens = getattr(usage, "prompt_tokens", None)
            context.n_output_tokens = getattr(usage, "completion_tokens", None)
        extra_body = options.pop("extra_body", {})
        context.metadata = {
            "profile": profile,
            "served_model": getattr(response, "model", None),
            "finish_reason": finish_reason,
            "request_sha256": request_hash(request),
            "wire_sha256": request_hash({**request, **options, **extra_body}),
        }
        message = getattr(choice, "message", None)
        text = getattr(message, "content", None)
        if not text and getattr(message, "refusal", None):
            text = message.refusal
        if not text and finish_reason == "content_filter":
            raise AgentSafetyRefusalError("Provider filtered the response")
        if text is None and finish_reason == "length":
            raise OutputTokenExceededError("Generation exhausted the output budget")
        if not isinstance(text, str):
            raise ApiError("Provider returned no message content")
        try:
            answer = text.encode("utf-8")
        except UnicodeEncodeError:
            raise ApiError("Provider returned invalid Unicode") from None
        if answer:
            context.metadata["answer_sha256"] = hashlib.sha256(answer).hexdigest()
        path = self.logs_dir / "answer.txt"
        try:
            path.write_bytes(answer)
            await environment.upload_file(path, "/logs/artifacts/answer.txt")
        except Exception as exc:  # noqa: BLE001 - backend exceptions have no common transport base
            # Only include the exception type. Transport messages can contain credentials.
            raise RuntimeRequestError(
                "deliver CMT answer", 0, type(exc).__name__
            ) from None
