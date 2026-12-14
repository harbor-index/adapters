import asyncio
import json
from pathlib import Path

from harbor.agents.agent_auth_resolution import ModelConnectionSpec, ProviderAccess
from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.model_api_format import ModelApiFormat

from fukuyamabench import upstream
from fukuyamabench.prompt import RESPONSE_PATH, split_instruction


class OriginalPathwayAgent(BaseAgent):
    """Answers a task with the original benchmark's own model call.

    The original harness sends one system prompt and one user prompt to a chat-completions endpoint
    and scores the reply. This agent recovers both prompts from the task instruction, sends them
    through the original's `call_vllm_api` (the "vllm" route of its `call_model`, which works with
    any OpenAI-compatible endpoint), and writes the reply to the response file. The request equals
    the original's.

    The endpoint and key come from Harbor's `--base-url` and `--api-key-name`, or from
    OPENAI_BASE_URL and OPENAI_API_KEY.
    """

    MODEL_CONNECTION = ModelConnectionSpec(
        default_provider="openai",
        agent_provider_access=ProviderAccess(
            api_key_candidate_names=["OPENAI_API_KEY"],
            base_url_candidate_names=["OPENAI_BASE_URL"],
        ),
        supported_api_formats=[ModelApiFormat.OPENAI_CHAT_COMPLETIONS],
    )
    capabilities = AgentCapabilities(base_url=True)

    def __init__(
        self,
        *args,
        temperature: float = 0.0,
        max_tokens: int = 14000,
        upstream_dir: str | None = None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self._temperature = float(temperature)
        self._max_tokens = int(max_tokens)
        self._upstream_dir = upstream_dir

    @staticmethod
    def name() -> str:
        return "fukuyamabench-original"

    def version(self) -> str | None:
        return upstream.COMMIT[:7]

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        connection = self.model_connection
        base_url = connection.execution_base_url
        if not (base_url and connection.api_key and connection.model_id):
            raise ValueError(
                "Pass the model with -m, and the endpoint and key with --base-url and "
                "--api-key-name (or OPENAI_BASE_URL and OPENAI_API_KEY)."
            )
        original = upstream.load(self._upstream_dir)
        runner = original.runner
        user_prompt = split_instruction(instruction, original.system_prompt)

        # The original's call_model passes its module-level VLLM_CONFIG to call_vllm_api. A config per
        # call keeps concurrent agents with different endpoints or models apart.
        config = {
            "base_url": base_url,
            "model": connection.model_id,
            "api_key": connection.api_key,
            "max_tokens": self._max_tokens,
        }
        try:
            text, usage = await asyncio.to_thread(
                runner.call_vllm_api,
                original.system_prompt,
                user_prompt,
                config,
                self._temperature,
            )
        except Exception as error:
            # call_model turns every API error into a failed call; Harbor retries the trial.
            raise RuntimeError(f"Model call failed: {error}") from error

        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "request.json").write_text(
            json.dumps(
                {
                    "model": connection.model_id,
                    "temperature": self._temperature,
                    "max_tokens": self._max_tokens,
                    "messages": [
                        {"role": "system", "content": original.system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "usage": usage,
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        response_file = Path(self.logs_dir) / "response.md"
        response_file.write_text(text, encoding="utf-8")
        await environment.upload_file(response_file, RESPONSE_PATH)

        if usage:
            context.n_input_tokens = usage["prompt_tokens"]
            context.n_output_tokens = usage["completion_tokens"]
