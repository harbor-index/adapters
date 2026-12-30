"""One proof attempt per task; no tools, file reads, or compiler feedback."""

import asyncio
from pathlib import Path

from harbor.agents.base import BaseAgent

from .parity import DEEPSEEK_MODEL, MODEL, complete, post


class WholeProofAgent(BaseAgent):
    transport = staticmethod(post)

    @staticmethod
    def name():
        return "olymmath-lean-whole-proof"

    def version(self):
        return "0.1.0"

    async def setup(self, environment):
        provider = "deepseek/" if MODEL == DEEPSEEK_MODEL else "bedrock/"
        if self.model_name not in {MODEL, provider + MODEL}:
            raise ValueError("Unexpected snapshot")

    async def run(self, instruction, environment, context):
        candidate = await asyncio.to_thread(
            complete, instruction, Path(self.logs_dir) / "proof", self.transport
        )
        await environment.upload_file(candidate, "/logs/artifacts/Candidate.lean")
