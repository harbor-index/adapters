"""Run with uv run --frozen --with harbor==0.29.0 harbor run
--agent-import-path ppbench_adapter.parity_agent:ParityAgent -m deepseek/deepseek-flash.
"""

import json
from types import SimpleNamespace

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext
from ppbench.benchmarks import AgentConfig, Strategy, StrategyResult, run_strategy
from pydantic_ai import Agent

from .parity import MODEL, SETTINGS, make_model, record_requests, summarize


def recover_prompt(instruction: str, role: str) -> str:
    start = f"<!-- PPBENCH_{role}_PROMPT_BEGIN -->\n"
    end = f"\n<!-- PPBENCH_{role}_PROMPT_END -->"
    if instruction.count(start) != 1 or instruction.count(end) != 1:
        raise ValueError(f"Expected exactly one {role} prompt")
    begin = instruction.index(start) + len(start)
    return instruction[begin : instruction.index(end, begin)]


class PromptStrategy(Strategy):
    """Use the pinned harness for streaming, timeouts, retry classification and backoff."""

    def __init__(self, instruction: str):
        self.system = recover_prompt(instruction, "SYSTEM")
        self.user = recover_prompt(instruction, "USER")

    def build_agent(self, puzzle, model_obj, model_name):
        return AgentConfig(
            agent=Agent(model_obj, system_prompt=self.system, retries=0),
            prompt=self.user,
        )

    def extract_result(self, puzzle, deps, output):
        # Harbor scores the artifact in the separate verifier.
        return StrategyResult(is_success=False, raw_output=output)


class ParityAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "ppbench-direct-ask"

    def version(self) -> str:
        return "1.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        pass

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        if self.model_name and self.model_name != MODEL:
            raise ValueError(f"Expected {MODEL}")
        model = make_model()
        requests = record_requests()
        try:
            # Only the harness's unused storage fields need a puzzle identifier.
            result = await run_strategy(
                PromptStrategy(instruction),
                SimpleNamespace(pid="harbor", id=self.logs_dir.parent.name, url=""),
                model,
                MODEL,
                max_retries=SETTINGS["max_retries"],
                request_timeout=SETTINGS["timeout_sec"],
            )
        finally:
            await model.client.close()

        stats = summarize(requests)
        stats["error"] = result.summary.error_type
        context.n_input_tokens = stats["input_tokens"]
        context.n_output_tokens = stats["output_tokens"]
        context.metadata = stats
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "response.json").write_text(json.dumps(stats, indent=2))
        if result.summary.error_type:
            raise RuntimeError(
                f"Direct-ask request failed: {result.summary.error_type}"
            )
        answer = self.logs_dir / "answer.md"
        answer.write_bytes(result.detail_data["raw_output"].encode("utf-8"))
        await environment.upload_file(answer, "/app/answer.md")
