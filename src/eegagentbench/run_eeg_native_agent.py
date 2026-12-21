"""Run the original EEGAgentBench agent inside a Harbor task, for parity.

The prompt, the model client, the action parser and the turn loop are the
upstream code (eeg_agent_bench at 279601a3), called the way `eeg-bench run` calls
them. Only the tools run somewhere else: each call goes to the task's eeg-tools MCP
server, which runs the same upstream tool code on the recording. The final answer
is then submitted through that server.

This file runs inside the task's main container. eeg_native_agent.py installs
eeg_agent_bench there and uploads the public scenario first. The model never sees
those files: it only gets the prompt and the tool replies.

A reply that the MCP server marks as an error, or a broken connection, means that
eeg-tools failed, not that the model made a mistake. The run then stops, is marked
invalid like an infrastructure failure upstream, and metric.py leaves it out.
Ordinary tool errors, such as a bad argument or an unknown tool, are normal
replies from the server and go back to the model, as in the original runtime.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import eeg_agent_bench.agents.adapters  # noqa: F401  (registers the adapters)
from eeg_agent_bench.agents.base import AgentAdapterFactory
from eeg_agent_bench.config import AgentConfig, RolloutConfig
from eeg_agent_bench.core.scenario import load_scenarios
from eeg_agent_bench.envs.base import Environment
from eeg_agent_bench.runners.run_scenario import _TOOL_BUDGET_NUDGE, run_scenario
from eeg_agent_bench.tasks.registry import display_task_id, get_task_bundle
from eeg_agent_bench.tools.registry import ToolRegistry
from eeg_agent_bench.types import AgentAction, Observation, Scenario
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

SUBMIT = "submit_final_answer"


class EegToolsError(RuntimeError):
    """The eeg-tools service failed. The run is invalid."""


class McpToolEnvironment(Environment):
    """Upstream ToolEnvironment, with the tool calls sent to the eeg-tools server."""

    def __init__(self, url: str):
        self.url = url

    async def _call(self, name: str, arguments: dict[str, Any]) -> str:
        async with streamable_http_client(self.url) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(name, arguments)
        text = "".join(getattr(part, "text", "") for part in result.content)
        if result.is_error:
            raise EegToolsError(f"eeg-tools returned an error for {name}: {text[:500]}")
        return text

    def call(self, name: str, arguments: dict[str, Any]) -> str:
        try:
            return asyncio.run(self._call(name, arguments))
        except EegToolsError:
            raise
        except Exception as error:
            raise EegToolsError(f"eeg-tools call {name} failed: {error!r}"[:600]) from error

    def reset(self, scenario: Scenario) -> list[dict[str, Any]]:
        return []

    def step(self, action: AgentAction) -> list[Observation]:
        observations = []
        for call in action.tool_calls or []:
            if call.name == SUBMIT:
                # Not a tool in the original runtime. The answer is submitted in main().
                observations.append(Observation(status="tool_not_available", tool_call_id=call.tool_call_id,
                                                error=f"Tool '{call.name}' is not allowed for this scenario."))
                continue
            started = time.monotonic()
            # The server adds the budget message to the last reply. Here the upstream loop adds it.
            reply = self.call(call.name, call.arguments).removesuffix("\n\n" + _TOOL_BUDGET_NUDGE)
            # The server already turned the upstream observation into text the way
            # Observation.to_message does, so str(content) gives the same message.
            observations.append(Observation(status="ok", content=reply, tool_call_id=call.tool_call_id,
                                            latency_ms=(time.monotonic() - started) * 1000))
        return observations

    def update_memory(self, action: AgentAction) -> Observation:
        return Observation(status="ok", content={"message": "Memory updated.", "content": action.memory_content})

    def invalid_action(self, action: AgentAction) -> Observation:
        return Observation(status="invalid_action", error="Action type not recognised.")

    def force_finalize(self, history: list[dict[str, Any]]) -> dict[str, Any]:
        return {}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-config", required=True, help="upstream agent YAML")
    parser.add_argument("--mcp-url", required=True)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--tools-config", required=True)
    parser.add_argument("--out-dir", default="/logs/agent")
    args = parser.parse_args()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    scenario = load_scenarios(args.scenario)[0]
    registry = ToolRegistry.from_config(args.tools_config)
    task = get_task_bundle(scenario.task_id).task
    agent_config = AgentConfig.from_yaml(args.agent_config)
    agent = AgentAdapterFactory.create(agent_config)
    # Same limits as `eeg-bench run`: the scenario's turn limit, 999 tool calls (none
    # for T1), 3 protocol retries.
    rollout = RolloutConfig(max_turns=scenario.access.max_turns,
                            max_tool_calls=0 if display_task_id(scenario.task_id) == "T1" else 999,
                            max_protocol_retries=3)
    env = McpToolEnvironment(args.mcp_url)
    messages = task.build_messages(scenario, registry.list_for_scenario(scenario))
    service_error = None
    try:
        result, trajectory = run_scenario(scenario, agent, env, registry, [], messages, rollout)
    except EegToolsError as error:
        service_error, trajectory = str(error), []
        result = None

    submitted = None
    if result is not None and not result.invalid and result.prediction:
        # A schema-invalid answer that upstream keeps after its retries is refused
        # three times by the server and then kept the same way.
        try:
            for _ in range(4):
                submitted = env.call(SUBMIT, result.prediction)
                if submitted.startswith("Final answer recorded"):
                    break
        except EegToolsError as error:
            service_error = str(error)

    accepted = submitted is None or submitted.startswith("Final answer recorded")
    invalid = service_error is not None or result.invalid or not accepted

    run = {"scenario_id": scenario.scenario_id,
           "status": "failed" if service_error else result.status,
           "invalid": invalid,
           "prediction": {} if service_error else result.prediction,
           "usage": None if result is None else result.usage,
           "error": service_error or result.error,
           "submitted_reply": submitted, "agent": agent_config.to_log_dict()}
    (out / "eeg-native-run.json").write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
    with (out / "eeg-native-trajectory.jsonl").open("w", encoding="utf-8") as f:
        for entry in trajectory:
            f.write(json.dumps(asdict(entry), ensure_ascii=False, default=str) + "\n")
    print(json.dumps({k: run[k] for k in ("scenario_id", "status", "invalid", "error")}))
    # An infrastructure failure is not a model answer. Upstream marks it invalid
    # and reruns it, so the trial fails here and metric.py leaves it out.
    return 1 if invalid else 0


if __name__ == "__main__":
    sys.exit(main())
