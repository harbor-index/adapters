import asyncio
import json
from pathlib import Path

from harbor.agents.agent_auth_resolution import ModelConnectionSpec, ProviderAccess
from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.model_api_format import ModelApiFormat
from openai import OpenAI

from nmrarena import upstream
from nmrarena.prompt import RESPONSE_PATH, split_instruction


class OriginalLLMTrackAgent(BaseAgent):
    """Answers a task with the original benchmark's own model call.

    llm_track.ipynb sends one system prompt and one user prompt to a chat-completions endpoint
    (temperature 1.0, 24K max tokens) and parses the reply. This agent recovers both prompts from the
    task instruction, sends them through the notebook's own `call_openrouter_meta` with the client
    pointed at Harbor's endpoint, and writes the reply to the response file. The request equals the
    original's.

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

    def __init__(self, *args, upstream_dir: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._upstream_dir = upstream_dir

    @staticmethod
    def name() -> str:
        return "nmrarena-original"

    def version(self) -> str | None:
        return upstream.COMMIT[:7]

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        connection = self.model_connection
        base_url = connection.execution_base_url
        if not (base_url and connection.api_key and connection.model_id):
            raise ValueError(
                "Pass the model with -m, and the endpoint and key with --base-url and "
                "--api-key-name (or OPENAI_BASE_URL and OPENAI_API_KEY)."
            )
        original = upstream.load(self._upstream_dir)
        caller = original.caller(OpenAI(base_url=base_url, api_key=connection.api_key))
        system_prompt = caller.system_prompt()
        user_prompt = split_instruction(instruction, system_prompt)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        meta = await asyncio.to_thread(caller.call_openrouter_meta, messages, connection.model_id)

        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "call.json").write_text(
            json.dumps({"model": connection.model_id, "messages": messages, **meta}, indent=2, ensure_ascii=False)
            + "\n",
            encoding="utf-8",
        )
        # The notebook's sweep reruns these two statuses instead of scoring them, so the trial fails
        # here and is rerun as well, rather than scoring 0.
        if meta["status"] in ("api_error", "empty"):
            raise RuntimeError(f"Model call {meta['status']}: {meta['error']}")
        response_file = Path(self.logs_dir) / "response.md"
        response_file.write_text(meta["response_text"], encoding="utf-8")
        await environment.upload_file(response_file, RESPONSE_PATH)

        usage = meta["usage"]
        context.n_input_tokens = usage["prompt_tokens"]
        context.n_output_tokens = usage["completion_tokens"]
