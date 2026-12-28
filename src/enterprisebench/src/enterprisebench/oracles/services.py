"""Read v1 business records through the benchmark's public MCP tools."""

import json
import os
from contextlib import asynccontextmanager

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from crm import query


@asynccontextmanager
async def endpoint(name, port):
    url = os.getenv(f"ENTERPRISEBENCH_{name}_MCP_URL", f"http://host.docker.internal:{port}/mcp")
    async with streamablehttp_client(url) as (reader, writer, _):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            yield session


async def call(session, name, **arguments):
    result = await session.call_tool(name, arguments)
    if result.isError:
        raise RuntimeError(f"{name}: {result.content}")
    data = json.loads(result.content[0].text)
    if isinstance(data, dict) and "error" in data:
        raise ValueError(f"{name}: {data['error']}")
    return data


async def records(session, statement):
    rows = []
    while True:
        page = await query(session, f"{statement} ORDER BY Id LIMIT 50 OFFSET {len(rows)}")
        rows.extend(page)
        if len(page) < 50:
            return rows


async def accounts_and_tickets(session):
    accounts = await records(session, "SELECT Id, Name, Tier__c, AnnualRecurringRevenue__c FROM Account")
    tickets = await records(session, "SELECT Id, AccountId, Subject, CreatedDate, Priority, Components__c "
                            "FROM Case WHERE Status IN ('open', 'in_progress')")
    for ticket in tickets:
        ticket["Components__c"] = [p for p in (ticket.get("Components__c") or "").split(";") if p]
    return {a["Id"]: a for a in accounts}, tickets


async def components_and_issues():
    async with endpoint("PM", 8011) as pm:
        components = await call(pm, "pm_list_components")
        issues = []
        while True:
            page = await call(pm, "pm_search_issues", jql="project = MPL", start_at=len(issues), max_results=30)
            issues.extend(page["issues"])
            if len(issues) >= page["total"]:
                break
            if not page["issues"]:
                raise ValueError("PM returned an incomplete page")
    return {c["id"]: c["name"] for c in components}, issues


async def documents(query_text):
    async with endpoint("FILES", 8013) as drive:
        hits = await call(drive, "search_files", query=query_text)
        docs = []
        for hit in hits["files"]:
            doc = await call(drive, "read_file_content", file_id=hit["id"])
            if doc.get("truncated"):
                raise ValueError(f"Truncated source: {doc['title']}")
            docs.append(doc)
    return docs


def money(value):
    return f"${value:,.0f}"
