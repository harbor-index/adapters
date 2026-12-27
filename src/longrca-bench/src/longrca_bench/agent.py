"""Harbor host-side All-at-once agent. Requires Harbor in the runner environment."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from harbor.agents.base import BaseAgent

from .all_at_once import build_prompt, predict


class AllAtOnce(BaseAgent):
    @staticmethod
    def name() -> str:
        return "longrca-all-at-once"

    def version(self) -> str:
        return "0.1.0"

    async def setup(self, environment):
        """No tools or credentials are installed in the task container."""

    async def run(self, instruction, environment, context):
        if not self.model_name:
            raise ValueError("All-at-once requires a model (-m)")
        with TemporaryDirectory() as tmp:
            history = Path(tmp) / "history.jsonl"
            await environment.download_file("/data/history.jsonl", history)
            prompt = build_prompt(instruction, history.read_text(encoding="utf-8"))
            prediction, metadata = await predict(self.model_name, prompt)
            context.n_input_tokens = metadata.get("n_input_tokens")
            context.n_output_tokens = metadata.get("n_output_tokens")
            context.metadata = metadata
            output = Path(tmp) / "prediction.json"
            output.write_text(json.dumps(prediction), encoding="utf-8")
            await environment.upload_file(output, "/workspace/prediction.json")
