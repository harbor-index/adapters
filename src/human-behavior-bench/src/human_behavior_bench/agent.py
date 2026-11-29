import asyncio
import json

from harbor.agents.base import BaseAgent

from .protocol import PARSE_ATTEMPTS, TEMPERATURE, Prediction, build_prompt, coerce_prediction
from .transport import StructuredChat


class HumanBehaviorDirect(BaseAgent):
    @staticmethod
    def name():
        return "human-behavior-direct"

    def version(self):
        return "0.1.0"

    async def setup(self, environment):
        pass

    async def run(self, instruction, environment, context):
        case_path = self.logs_dir / "case.json"
        await environment.download_file("/workspace/case.json", case_path)
        case = json.loads(case_path.read_text())
        prompt = build_prompt(case)
        if not instruction.startswith(prompt):
            raise ValueError("Harbor instruction differs from the pinned notebook prompt")
        llm = StructuredChat(self.model_name, self.logs_dir / "requests.jsonl")
        for _ in range(PARSE_ATTEMPTS):
            raw = await asyncio.to_thread(
                llm.prompt, prompt, schema=Prediction, temperature=TEMPERATURE,
                seed=0, extra_api_params={"max_tokens": 2048},
            )
            if coerce_prediction(raw.values, case) is not None:
                break
        # Save raw values. The verifier runs upstream normalization exactly once.
        output = self.logs_dir / "prediction.json"
        output.write_text(json.dumps({"values": raw.values}))
        await environment.upload_file(output, "/workspace/prediction.json")
