"""Single-call parity agent. Run from a host with Harbor installed."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from harbor.agents.base import BaseAgent

from braillebench.vision import MODEL, PROMPT, transcribe


class BrailleAgent(BaseAgent):
    @staticmethod
    def name():
        return "braillebench-vision"

    def version(self):
        return "0.1.0"

    async def setup(self, environment):
        if self.model_name not in {MODEL, "openai/" + MODEL}:
            raise ValueError("Expected the pinned GPT-5.4 snapshot")

    async def run(self, instruction, environment, context):
        if instruction.splitlines()[0] != PROMPT:
            raise ValueError("Unexpected prompt")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "image.png"
            await environment.download_file("/workspace/image.png", path)
            log = Path(self.logs_dir) / "vision"
            await asyncio.to_thread(transcribe, path.read_bytes(), log)
            await environment.upload_file(
                log / "answer.txt", "/logs/artifacts/answer.txt"
            )
