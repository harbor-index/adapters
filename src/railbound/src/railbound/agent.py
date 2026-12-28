import asyncio
import json

from harbor.agents.base import BaseAgent

from .protocol import model_prompt
from .receipt import load_config, save_receipt


class RailboundAgent(BaseAgent):
    @staticmethod
    def name():
        return "railbound"

    def version(self):
        return "0.1.0"

    async def setup(self, environment):
        pass

    async def run(self, instruction, environment, context):
        from models import create_provider, image_part

        config = load_config(self.model_name)

        board = self.logs_dir / "board.png"
        await environment.download_file("/app/board.png", board)
        message = {
            "role": "user",
            "content": [
                {"type": "text", "text": model_prompt(instruction)},
                image_part(board),
            ],
        }
        provider = create_provider(config)
        try:
            response = await asyncio.to_thread(provider.complete, [message])
        finally:
            if hasattr(provider, "close"):
                provider.close()

        save_receipt(response, self.logs_dir / "receipt.json")
        usage = response.usage or {}
        context.n_input_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
        context.n_output_tokens = usage.get(
            "completion_tokens", usage.get("output_tokens")
        )
        context.n_cache_tokens = (usage.get("prompt_tokens_details") or {}).get(
            "cached_tokens", usage.get("cached_tokens")
        )
        context.metadata = {
            "model": config.api_model,
            "finish": response.finish_reason,
            "id": response.raw.get("id"),
        }
        answer = self.logs_dir / "answer.txt"
        answer.write_bytes(response.text.encode("utf8"))
        (self.logs_dir / "usage.json").write_text(
            json.dumps(
                {
                    "usage": response.usage,
                    "finish": response.finish_reason,
                    "elapsed_seconds": response.elapsed_seconds,
                }
            )
        )
        if response.finish_reason != "stop" or not response.text.strip():
            raise RuntimeError("Incomplete model output")
        await environment.upload_file(answer, "/app/answer.txt")
