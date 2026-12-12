"""Harbor agent. The key stays in the host process, outside the task."""

import asyncio
import os
from pathlib import Path
import tempfile

from harbor.agents.base import BaseAgent
from ds_point import MODEL, VERSION, query, split_instruction


class DeepSeekPoint(BaseAgent):
    @staticmethod
    def name():
        return "deepseek-point"

    def version(self):
        return VERSION

    async def setup(self, environment):
        if self.model_name not in (MODEL, "deepseek/" + MODEL):
            raise ValueError("Unexpected model")

    async def run(self, instruction, environment, context):
        scene, prompt = split_instruction(instruction)
        stage = os.environ["REFSPATIAL_DEEPSEEK_STAGE"]
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / scene
            await environment.download_file("/workspace/" + scene, image)
            record = await asyncio.to_thread(
                query, image, prompt, stage, "harbor", self.logs_dir
            )
            reply = Path(tmp) / "answer.txt"
            reply.write_text(record["text"], encoding="utf-8")
            await environment.upload_file(reply, "/workspace/answer.txt")
        usage = record["usage"]
        context.n_input_tokens = usage["prompt_tokens"]
        context.n_output_tokens = usage["completion_tokens"]
        context.n_cache_tokens = usage["prompt_cache_hit_tokens"]
        context.metadata = {
            k: record[k] for k in ("id", "body_sha256", "response_model")
        }
