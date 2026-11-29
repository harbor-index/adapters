"""Use the same CRM tool and response endpoint available to a DevRev v1 agent."""

import asyncio
import json
import os
from urllib.request import Request, urlopen

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


async def query(session, statement):
    result = await session.call_tool("crm_query", {"soql": statement})
    if result.isError:
        raise RuntimeError(f"crm_query failed: {result.content}")
    payload = json.loads(result.content[0].text)
    if "error" in payload:
        raise ValueError(payload["error"])
    return payload["records"]


async def ticket_counts(session, account_id):
    count = f"SELECT COUNT() FROM Case WHERE AccountId = '{account_id}'"
    total, = await query(session, count)
    active, = await query(session, count + " AND Status IN ('open', 'in_progress')")
    return total["expr0"], active["expr0"]


def table(headers, rows):
    def line(values):
        fields = [str(v).replace("|", r"\|").replace("\n", " ") for v in values]
        return "| " + " | ".join(fields) + " |"

    return "\n".join([line(headers), line(["---"] * len(headers)), *(line(row) for row in rows)])


async def submit_answer(build_answer):
    crm = os.environ.get("ENTERPRISEBENCH_CRM_MCP_URL", "http://host.docker.internal:8012/mcp")
    async with streamablehttp_client(crm) as (reader, writer, _):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            answer = await build_answer(session)
    submit = os.environ.get("ENTERPRISEBENCH_SUBMIT_URL", "http://localhost:8000/submit_agent_response")
    request = Request(submit, data=json.dumps({"assistant": answer}).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
    with urlopen(request, timeout=30) as response:
        receipt = json.load(response)
    if receipt.get("status") != "accepted" or receipt.get("task_finished") is not True:
        raise RuntimeError(f"Unexpected submission response: {receipt}")


def run(build_answer):
    asyncio.run(submit_answer(build_answer))
