import asyncio
from loopsbench.agents.base_agent import BaseAgent, AgentResult
from gemini_terminal import solve


class GeminiTerminal(BaseAgent):
    @staticmethod
    def name():
        return "gemini-terminal"

    def perform_task(self, instruction, session, logging_dir=None, timeout_sec=None):
        async def execute(command):
            code, data = session._container.exec_run(["bash", "-c", command])
            return f"exit {code}\n" + data.decode(errors="replace")

        inputs, outputs = asyncio.run(asyncio.wait_for(
            solve(instruction, execute, logging_dir), timeout=timeout_sec))
        return AgentResult(total_input_tokens=inputs, total_output_tokens=outputs)
