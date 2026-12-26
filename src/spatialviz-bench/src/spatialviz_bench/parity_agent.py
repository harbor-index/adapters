import asyncio
import json
import time
from pathlib import Path

from harbor.agents.agent_auth_resolution import ModelConnectionSpec, ProviderAccess
from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import UnknownApiError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from harbor.models.model_api_format import ModelApiFormat

from spatialviz_bench import source
from spatialviz_bench.prompt import ANSWER_PATH, IMAGE_PATH, split_instruction

# evaluate.py's command-line defaults for --max_retries and --request_interval.
MAX_RETRIES = 3
REQUEST_INTERVAL_SEC = 1.0


def call_original(get_response, api_key, base_url, model, image_path, text, sleep=time.sleep):
    """run_model_for_item's attempt loop around get_response (evaluate.py lines 594-677).

    Returns the reply and one status per attempt. An exception, or a reply the original's
    post-processing raises on (a non-string that is not empty), is a failed attempt and is retried.
    An empty non-string reply such as None is not retried there; it is stored and its get_answer
    then fails, so it is returned as "no_reply".
    """
    attempts = []
    for _ in range(MAX_RETRIES):
        try:
            response, _ = get_response(api_key, base_url, model, image_path, text)
            if isinstance(response, str):
                attempts.append({"status": "ok"})
                sleep(REQUEST_INTERVAL_SEC)
                return response, attempts
            if not response:
                attempts.append({"status": "no_reply", "response": repr(response)})
                sleep(REQUEST_INTERVAL_SEC)
                return None, attempts
            raise TypeError(f"get_response returned {type(response).__name__}, not a reply")
        except Exception as error:  # noqa: BLE001 - run_model_for_item in evaluate.py retries on any exception
            attempts.append({"status": "error", "error": f"{type(error).__name__}: {error}"})
            sleep(REQUEST_INTERVAL_SEC)
    return None, attempts


class OriginalEvaluateAgent(BaseAgent):
    """Answers a task with the original benchmark's own model call.

    evaluate.py sends one request per question through get_response: a fixed system prompt, then
    the question image as a base64 data URL and the formatted question text. This agent downloads
    the task's image, recovers the original text from the instruction, and calls the pinned
    get_response with Harbor's endpoint, retrying as run_model_for_item does. The request equals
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

    @staticmethod
    def name() -> str:
        return "spatialviz-original"

    def version(self) -> str | None:
        return source.UPSTREAM_COMMIT[:7]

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
        evaluate = source.load_evaluate()
        text = split_instruction(instruction)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        # The original names the data URL's image type after the file extension, so keep ".png".
        image_file = Path(self.logs_dir) / "image.png"
        try:
            await environment.download_file(IMAGE_PATH, image_file)
        except Exception as error:
            # A failed transfer is not a model answer; end the trial without a valid reward.
            raise UnknownApiError(f"Could not download {IMAGE_PATH}: {error}") from error

        response, attempts = await asyncio.to_thread(
            call_original,
            evaluate.get_response,
            connection.api_key,
            base_url,
            connection.model_id,
            str(image_file),
            text,
        )
        (self.logs_dir / "call.json").write_text(
            json.dumps(
                {"model": connection.model_id, "text": text, "attempts": attempts, "response": response},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        # The original writes "Failed!!!" after the last failed attempt, and get_answer leaves those
        # records out of the score; on an empty reply its get_answer stops with an error. Neither
        # yields a score there, so the trial ends with an error Harbor counts as having no valid reward.
        if attempts[-1]["status"] != "ok":
            raise UnknownApiError(f"No reply the original would score: {attempts[-1]}")
        answer_file = Path(self.logs_dir) / "answer.txt"
        answer_file.write_text(response, encoding="utf-8")
        try:
            await environment.upload_file(answer_file, ANSWER_PATH)
        except Exception as error:
            raise UnknownApiError(f"Could not upload the reply to {ANSWER_PATH}: {error}") from error
