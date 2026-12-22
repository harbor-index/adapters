from harbor.agents.base import BaseAgent
from gemini_terminal import solve


class GeminiTerminal(BaseAgent):
    @staticmethod
    def name():
        return "gemini-terminal"

    def version(self):
        return "1.0"

    async def setup(self, environment):
        pass

    async def run(self, instruction, environment, context):
        async def execute(command):
            result = await environment.exec(command=f"({command}) 2>&1", timeout_sec=105)
            return f"exit {result.return_code}\n" + (result.stdout or "") + (result.stderr or "")

        context.n_input_tokens, context.n_output_tokens = await solve(instruction, execute, self.logs_dir)
