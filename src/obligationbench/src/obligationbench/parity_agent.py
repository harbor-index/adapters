"""ObligationBench's own prediction step as a Harbor agent, for the parity runs.

It sends upstream's prompt as one chat completion, with the request that upstream's
ChatBackend builds, and saves the reply as /app/answer.json. With replay, it saves the reply
that upstream got to the same prompt instead (see parity.py).

If there is no reply, or anything else goes wrong on our side, the trial ends in ApiError.
Harbor 0.26 and newer leaves such trials out of the score, so an outage is never counted as
a wrong answer. To run them again, and those where the judge could not be reached:

    harbor jobs resume -p jobs/<job> -f ApiError -f RewardFileNotFoundError

run_obligationbench_parity.yaml shows how to start it. This module needs Harbor; the rest
of the package does not.
"""

from __future__ import annotations

import os
from pathlib import Path

import openai
from harbor.agents.base import BaseAgent
from harbor.agents.installed.base import ApiError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from .parity import answer_file, original_prompt, saved_answers

TRIES = 3
TIMEOUT_SEC = 600


class ObligationBenchLLM(BaseAgent):
    """One request, no tools. The model name is sent to the endpoint as given.

    max_output_tokens and parameters are what the model's entry in upstream's
    configs/models.json has under these names. replay is the path of upstream's predictions;
    then no request is sent and no key is needed.
    """

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        max_output_tokens: int = 4096,
        parameters: dict | None = None,
        replay: str | None = None,
        **kwargs,
    ):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        self._saved = saved_answers(Path(replay)) if replay else None
        if replay:
            return
        api_key = os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not model_name or not api_key:
            raise ValueError("obligationbench-llm needs a model name and MODEL_API_KEY (or OPENAI_API_KEY)")
        base_url = os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
        self._client = openai.AsyncOpenAI(api_key=api_key, base_url=base_url, timeout=TIMEOUT_SEC)
        self._request = {
            "model": model_name,
            "n": 1,
            "max_tokens": max_output_tokens,
            "extra_body": parameters or {},
        }

    @staticmethod
    def name() -> str:
        return "obligationbench-llm"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        pass

    async def ask(self, prompt: str) -> openai.types.chat.ChatCompletion:
        messages = [{"role": "user", "content": prompt}]
        for attempt in range(1, TRIES + 1):
            try:
                completion = await self._client.chat.completions.create(messages=messages, **self._request)
                if completion.choices[0].message:
                    return completion
                error = "no message in the reply"
            except Exception as e:  # noqa: BLE001 - any failed request is sent again
                error = repr(e)
            self.logger.warning("Request %d/%d failed: %s", attempt, TRIES, error)
        raise ApiError(f"no reply from {self.model_name} after {TRIES} tries: {error}")

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        try:
            await self.answer(instruction, environment, context)
        except ApiError:
            raise
        except Exception as e:  # Harbor would score any other exception as a wrong answer
            raise ApiError(f"the task could not be answered: {e!r}") from e

    async def answer(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        guard_input = self.logs_dir / "guard_input.json"
        await environment.download_file("/app/guard_input.json", guard_input)
        prompt = original_prompt(instruction, guard_input.read_bytes().decode("utf-8"))
        guard_input.unlink()

        answer = self.logs_dir / "answer.json"
        text, problem = await self.reply(prompt, context)
        if problem:
            context.metadata = {"reply_problem": problem}  # counted by parity.py
        answer.write_text(text, encoding="utf-8", newline="\n")
        await environment.upload_file(answer, "/app/answer.json")

    async def reply(self, prompt: str, context: AgentContext) -> tuple[str, str | None]:
        """Return the text for the answer file, and why if it is not the reply."""
        if self._saved is not None:
            if prompt not in self._saved:
                raise ApiError("the replayed file has no reply to this task's prompt")
            return self._saved[prompt]

        completion = await self.ask(prompt)
        (self.logs_dir / "response.json").write_text(completion.model_dump_json(indent=2), encoding="utf-8")
        if usage := completion.usage:
            context.n_input_tokens = usage.prompt_tokens
            context.n_output_tokens = usage.completion_tokens
            context.cost_usd = getattr(usage, "cost", None)  # OpenRouter reports it

        choice = completion.choices[0]
        # As upstream: a reply that was cut off counts as an empty list, even if it can be read.
        return answer_file(choice.message.content or "", complete=choice.finish_reason == "stop")
