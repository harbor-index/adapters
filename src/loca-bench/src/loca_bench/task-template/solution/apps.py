"""Small client for the simulated apps, using the same MCP endpoints as the agent."""

import json
import os
from typing import Self

from fastmcp import Client

BASE_URL = os.environ.get("LOCA_SERVICES_URL", "http://loca-services:8000")


class App:
    def __init__(self, name: str):
        self._client = Client(f"{BASE_URL}/{name}/mcp")

    async def __aenter__(self) -> Self:
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *exc) -> None:
        await self._client.__aexit__(*exc)

    async def text(self, tool: str, **args) -> str:
        """Call a tool and return its text, raising if the tool reports an error."""
        result = await self._client.call_tool(tool, args)
        return "\n".join(block.text for block in result.content)

    async def json(self, tool: str, **args):
        return json.loads(await self.text(tool, **args))
