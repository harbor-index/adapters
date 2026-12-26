"""BabyVision's own evaluation as a Harbor agent, for the parity runs.

It sends one chat completion per question, as evaluate_model.py does, with the same
client, request, timeout and number of tries. The whole reply goes to /app/answer.txt,
and the verifier takes the last \\boxed{...} from it, as upstream does.

If a question gets no reply, or a file can't be copied from or to the container, the
trial ends in ApiError. Harbor 0.26 and newer leaves such trials out of the score, so
an outage is never counted as a wrong answer. To run them again:

    harbor jobs resume -p jobs/<job> -f ApiError

run_babyvision_parity.yaml shows how to start it. This module needs Harbor; the rest of
the package does not.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable
from pathlib import Path, PurePosixPath

import openai
from harbor.agents.base import BaseAgent
from harbor.agents.installed.base import ApiError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from .parity import chat_request, split_instruction

TRIES = 3
TIMEOUT_SEC = 1800


async def copied(transfer: Awaitable[None]) -> None:
    try:
        await transfer
    except Exception as e:  # each kind of environment has its own errors
        raise ApiError(f"could not copy a file from or to the container: {e!r}") from e


class BabyVisionLLM(BaseAgent):
    """One request, no tools. The model name is sent to the endpoint as given."""

    def __init__(self, logs_dir: Path, model_name: str | None = None, **kwargs):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        api_key = os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not model_name or not api_key:
            raise ValueError("babyvision-llm needs a model name and MODEL_API_KEY (or OPENAI_API_KEY)")
        base_url = os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
        self._client = openai.AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=TIMEOUT_SEC)

    @staticmethod
    def name() -> str:
        return "babyvision-llm"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        pass

    async def ask(self, request: dict) -> openai.types.chat.ChatCompletion:
        for attempt in range(1, TRIES + 1):
            try:
                completion = await self._client.chat.completions.create(**request)
                if completion.choices[0].message:
                    return completion
                error = "no message in the reply"
            except Exception as e:  # noqa: BLE001 - upstream tries again after any error
                error = repr(e)
            self.logger.warning("Request %d/%d failed: %s", attempt, TRIES, error)
        raise ApiError(f"no reply from {self.model_name} after {TRIES} tries: {error}")

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        image_path, prompt = split_instruction(instruction)
        local_image = self.logs_dir / PurePosixPath(image_path).name
        await copied(environment.download_file(image_path, local_image))
        request = chat_request(self.model_name, prompt, image_path, local_image.read_bytes())
        local_image.unlink()

        completion = await self.ask(request)
        (self.logs_dir / "response.json").write_text(completion.model_dump_json(indent=2), encoding="utf-8")
        if usage := completion.usage:
            context.n_input_tokens = usage.prompt_tokens
            context.n_output_tokens = usage.completion_tokens
            context.cost_usd = getattr(usage, "cost", None)  # OpenRouter reports it

        # A reply without text is scored as a wrong answer, as upstream does.
        answer = self.logs_dir / "answer.txt"
        answer.write_text(completion.choices[0].message.content or "", encoding="utf-8", newline="\n")
        await copied(environment.upload_file(answer, "/app/answer.txt"))
