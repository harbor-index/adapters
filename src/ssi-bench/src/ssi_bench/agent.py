"""One-turn SSI-Bench agent matching the authors' VLMEvalKit OpenAI wrapper."""

import base64
import hashlib
import json
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from openai import AsyncOpenAI, OpenAIError
from PIL import Image


def encode_view(raw: bytes) -> str:
    # SSIBenchDataset.dump_image saves a JPEG, then prepare_itlist reopens it,
    # applies thumbnail(512, 512), and encodes another JPEG for the wire.
    dumped, wire = BytesIO(), BytesIO()
    with Image.open(BytesIO(raw)) as original:
        original.save(dumped, format="JPEG")
    with Image.open(dumped) as image:
        image.thumbnail((512, 512))
        image.save(wire, format="JPEG")
    return base64.b64encode(wire.getvalue()).decode("ascii")


def build_request(model: str, question: str, images: list[bytes]) -> dict:
    if len(images) not in (4, 5, 6):
        raise ValueError("Expected four to six ordered image views")
    content = [
        {
            "type": "image_url",
            "image_url": {
                "detail": "low",
                "url": f"data:image/jpeg;base64,{encode_view(image)}",
            },
        }
        for image in images
    ]
    content.append({"type": "text", "text": question})
    return {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "n": 1,
        "temperature": 0,
        "max_tokens": 2048,
    }


def payload_sha256(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class SSIAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "ssi-ranking"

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
        # The CLI instructions include file handling, which is not part of the VQA prompt.
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            await environment.download_file(
                "/app/view_count.txt", work / "view_count.txt"
            )
            count = int((work / "view_count.txt").read_text(encoding="ascii"))
            if count not in (4, 5, 6):
                raise ValueError("Invalid number of views")
            views = [f"view{i}.jpg" for i in range(1, count + 1)]
            for name in [*views, "question.txt"]:
                await environment.download_file(f"/app/{name}", work / name)
            question = (work / "question.txt").read_bytes().decode("utf-8")
            payload = build_request(
                self.model_name,
                question,
                [(work / name).read_bytes() for name in views],
            )
            answer = await self._complete(payload, context)
            output = work / "answer.txt"
            output.write_bytes(answer.encode("utf-8"))
            await environment.upload_file(output, "/app/answer.txt")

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
            raise RuntimeError(f"SSI request failed: {type(exc).__name__}") from None
        finally:
            record["finished_at"] = datetime.now(UTC).isoformat()
            context.metadata = record
            self.logs_dir.mkdir(parents=True, exist_ok=True)
            (self.logs_dir / "request.json").write_text(
                json.dumps(record, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
