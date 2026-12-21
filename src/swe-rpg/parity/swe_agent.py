from harbor.agents.installed.claude_code import ClaudeCode

from modal_relay import modal_relay
from settings import MODEL


class SweModalClaude(ClaudeCode):
    async def run(self, instruction, environment, context):
        if self._resolved_model_name() != MODEL:
            raise ValueError("unexpected provider routing")
        if self.options.disallowed_tools != "WebSearch,WebFetch":
            raise ValueError("web tools must be disabled")
        async with modal_relay(environment._sandbox, self.logs_dir.parent / "route.jsonl"):
            await super().run(instruction, environment, context)
