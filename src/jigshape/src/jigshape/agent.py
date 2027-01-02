"""One zero-shot request using the JigShape shape-constrained listings."""

import base64
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from openai import AsyncOpenAI, OpenAIError


def build_request(model: str, system: str, question: str, layout: bytes) -> dict:
    url = "data:image/png;base64," + base64.b64encode(layout).decode("ascii")
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"detail": "high", "url": url}},
                    {"type": "text", "text": question},
                ],
            },
        ],
        "temperature": 0,
        "max_tokens": 16384,
    }


def payload_sha256(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class JigShapeAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "jigshape-vlm"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        if not self.model_name:
            raise ValueError("Specify the agreed model snapshot with --model")
        if not self._get_env("OPENAI_API_KEY"):
            raise ValueError("OPENAI_API_KEY is required")

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        # Keep file handling out of the benchmark prompt.
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name in ("system.txt", "question.txt", "layout.png"):
                await environment.download_file(f"/app/{name}", work / name)
            payload = build_request(
                self.model_name,
                (work / "system.txt").read_bytes().decode("utf-8"),
                (work / "question.txt").read_bytes().decode("utf-8"),
                (work / "layout.png").read_bytes(),
            )
            answer = await self._complete(payload, context)
            output = work / "answer.json"
            output.write_bytes(answer.encode("utf-8"))
            await environment.upload_file(output, "/app/answer.json")

    async def _complete(self, payload: dict, context: AgentContext) -> str:
        record = {
            "agent": f"{self.name()}@{self.version()}",
            "model": self.model_name,
            "payload_sha256": payload_sha256(payload),
            "started_at": datetime.now(UTC).isoformat(),
            "failed_call": True,
        }
        try:
            async with AsyncOpenAI(
                api_key=self._get_env("OPENAI_API_KEY"),
                base_url=self._get_env("OPENAI_BASE_URL"),
                timeout=300.0,
                max_retries=3,
            ) as client:
                result = await client.chat.completions.create(**payload)
            if (
                not result.choices
                or result.choices[0].finish_reason == "content_filter"
            ):
                raise RuntimeError("No usable completion")
            choice = result.choices[0]
            answer = (choice.message.content or "").strip()
            usage = result.usage
            if usage:
                context.n_input_tokens = usage.prompt_tokens
                context.n_output_tokens = usage.completion_tokens
                if usage.prompt_tokens_details:
                    context.n_cache_tokens = usage.prompt_tokens_details.cached_tokens
            record.update(
                served_model=result.model,
                response=answer,
                usage=usage.model_dump(exclude_none=True) if usage else None,
                finish_reason=choice.finish_reason,
                failed_call=False,
            )
            return answer
        except (OpenAIError, RuntimeError, ValueError) as exc:
            # API error bodies can echo the credentials or the base64 request.
            record["error_type"] = type(exc).__name__
            raise RuntimeError(
                f"JigShape request failed: {type(exc).__name__}"
            ) from None
        finally:
            record["finished_at"] = datetime.now(UTC).isoformat()
            context.metadata = record
            self.logs_dir.mkdir(parents=True, exist_ok=True)
            (self.logs_dir / "request.json").write_text(
                json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
