"""CL-bench's own inference as a Harbor agent, for the parity runs.

It sends the conversation as one chat completion, as infer.py does, with the same client,
request and number of tries, and saves the reply as /app/answer.md. With replay, it saves the
reply that infer.py got to the same conversation instead (see parity.py).

If there is no reply, or anything else goes wrong on our side, the trial ends in ApiError.
Harbor 0.26 and newer leaves such trials out of the score, so an outage is never counted as
a wrong answer. To run them again, and those where the judge could not be reached:

    harbor jobs resume -p jobs/<job> -f ApiError -f RewardFileNotFoundError

run_clbench-life_parity.yaml shows how to start it. This module needs Harbor; the rest of
the package does not.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import openai
from harbor.agents.base import BaseAgent
from harbor.agents.installed.base import ApiError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from .parity import conversation, read_messages, saved_replies

TRIES = 3
RETRY_SEC = 3


class CLBenchLifeLLM(BaseAgent):
    """One request, no tools. The model name is sent to the endpoint as given.

    replay is the path of infer.py's output; then no request is sent and no key is needed.
    """

    def __init__(self, logs_dir: Path, model_name: str | None = None, replay: str | None = None, **kwargs):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        self._saved = saved_replies(Path(replay)) if replay else None
        if replay:
            return
        api_key = os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not model_name or not api_key:
            raise ValueError("clbench-life-llm needs a model name and MODEL_API_KEY (or OPENAI_API_KEY)")
        base_url = os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
        self._client = openai.AsyncOpenAI(api_key=api_key, base_url=base_url)

    @staticmethod
    def name() -> str:
        return "clbench-life-llm"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        pass

    async def ask(self, messages: list[dict[str, str]]) -> openai.types.chat.ChatCompletion:
        for attempt in range(1, TRIES + 1):
            try:
                completion = await self._client.chat.completions.create(model=self.model_name, messages=messages)
                if completion.choices[0].message:
                    return completion
                error = "no message in the reply"
            except Exception as e:  # noqa: BLE001 - upstream tries again after any error
                error = repr(e)
            self.logger.warning("Request %d/%d failed: %s", attempt, TRIES, error)
            if attempt < TRIES:
                await asyncio.sleep(RETRY_SEC)
        raise ApiError(f"no reply from {self.model_name} after {TRIES} tries: {error}")

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        try:
            await self.answer(environment, context)
        except ApiError:
            raise
        except Exception as e:  # Harbor would score any other exception as a wrong answer
            raise ApiError(f"the task could not be answered: {e!r}") from e

    async def answer(self, environment: BaseEnvironment, context: AgentContext) -> None:
        folder = self.logs_dir / "messages"
        folder.mkdir(parents=True, exist_ok=True)
        await environment.download_dir("/app/messages", folder)

        answer = self.logs_dir / "answer.md"
        answer.write_text(await self.reply(read_messages(folder), context), encoding="utf-8", newline="\n")
        await environment.upload_file(answer, "/app/answer.md")

    async def reply(self, messages: list[dict[str, str]], context: AgentContext) -> str:
        """Return the text for the answer file."""
        if self._saved is not None:
            if conversation(messages) not in self._saved:
                raise ApiError("the replayed file has no reply to this task's conversation")
            return self._saved[conversation(messages)]

        completion = await self.ask(messages)
        (self.logs_dir / "response.json").write_text(completion.model_dump_json(indent=2), encoding="utf-8")
        if usage := completion.usage:
            context.n_input_tokens = usage.prompt_tokens
            context.n_output_tokens = usage.completion_tokens
            context.cost_usd = getattr(usage, "cost", None)  # OpenRouter reports it
        # A reply without text scores 0, as upstream does.
        return completion.choices[0].message.content or ""
