"""Run one Global LLM request from the host and submit the workflow to Harbor."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from harbor.agents.base import BaseAgent

from agentorch.client import GlobalClient


class AgentOrchGlobalAgent(BaseAgent):
    def __init__(self, *, model_name: str, **kwargs) -> None:
        kwargs.pop("skip_model_parsing", None)
        super().__init__(model_name=model_name, skip_model_parsing=True, **kwargs)
        self.client = GlobalClient(model_name)

    @staticmethod
    def name() -> str:
        return "agentorch-global"

    def version(self) -> str:
        return "0.1.0"

    async def setup(self, environment) -> None:
        return None

    async def run(self, instruction, environment, context) -> None:
        with TemporaryDirectory(prefix="agentorch-global-") as temp:
            path = Path(temp)
            for role in ("system", "user"):
                await environment.download_file(
                    f"/workspace/{role}.txt", path / f"{role}.txt"
                )
            system = (path / "system.txt").read_text(encoding="utf-8")
            user = (path / "user.txt").read_text(encoding="utf-8")
            try:
                raw = await asyncio.to_thread(
                    self.client.complete, system, [{"role": "user", "content": user}]
                )
            finally:
                (self.logs_dir / "requests.json").write_text(
                    json.dumps(self.client.records, indent=2) + "\n"
                )
            (path / "plan.json").write_text(raw, encoding="utf-8")
            await environment.upload_file(path / "plan.json", "/workspace/plan.json")
        usages = [
            record["usage"] for record in self.client.records if record.get("usage")
        ]
        if usages:
            context.n_input_tokens = sum(
                usage.get("prompt_tokens", 0) for usage in usages
            )
            context.n_output_tokens = sum(
                usage.get("completion_tokens", 0) for usage in usages
            )
