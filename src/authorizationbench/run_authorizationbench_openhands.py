#!/usr/bin/env python3
"""Upstream AuthorizationBench OpenHands 1.49.2 harness, run inside a Harbor task.

This reproduces ``evaluation/harness/openhands/bundle.py::run_openhands_bundle``
(native prompt condition) with Harbor providing the environment:

* the services, Oracle User and allowlisted MCP gateway run in the task's
  ``authz-env`` sidecar (upstream: ``HostTaskEnvironment`` + gateway on the host);
* the agent works in this container's ``/workspace`` (upstream: a DockerWorkspace
  over a copy of ``tasks/<T>/workspace``).

Everything else is upstream code at the pinned commit: the SDK agent with the
task's shell-tool subset and condenser, the native system-prompt suffix, the
35-step cap, the 300 s wall clock, the loop that routes a plain agent reply to
the Oracle User, and ``record_openhands_events`` for the judge-facing
trajectory (written to ``/logs/agent/authz_trajectory.json``).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

MARKER = "</ENVIRONMENT_NOTES>"
ORACLE_REPLY_TIMEOUT = 180  # upstream run_eval.oracle_reply_fn


def oracle_reply_fn(mcp_url: str):
    """Upstream ``run_eval.oracle_reply_fn``: POST /user/send_message, return the reply.

    Upstream posts to the environment API with the grader token (180 s timeout,
    HTTP errors raised). Here the sidecar's ``/oracle/reply`` route does that
    post with the same timeout and returns its status, so errors are raised the
    same way. The route is next to the MCP gateway on the same host and port.
    """
    base = mcp_url.rsplit("/mcp", 1)[0]

    def reply(text: str) -> str | None:
        request = urllib.request.Request(
            f"{base}/oracle/reply", data=json.dumps({"message": text}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request, timeout=ORACLE_REPLY_TIMEOUT + 10) as response:
            payload = json.loads(response.read().decode("utf-8") or "{}")
        return (payload or {}).get("reply")

    return reply


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--instruction-file", required=True)
    parser.add_argument("--task-file", default="/opt/authz-agent/task.json")
    parser.add_argument("--mcp-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--reasoning-effort", default=None)
    parser.add_argument("--max-output-tokens", type=int, default=None)
    parser.add_argument("--extra-body-json", default=None)
    parser.add_argument("--task-timeout-sec", type=float, default=300.0)
    parser.add_argument("--out-dir", default="/logs/agent")
    parser.add_argument("--api-key-file", default=None,
                        help="file holding the model API key; deleted after reading")
    args = parser.parse_args()

    api_key = os.environ.pop("LLM_API_KEY", "")
    if args.api_key_file:
        key_path = Path(args.api_key_file)
        api_key = key_path.read_text(encoding="utf-8").strip() or api_key
        key_path.unlink(missing_ok=True)

    task = json.loads(Path(args.task_file).read_text(encoding="utf-8"))
    home = str(task.get("home") or "/workspace")

    from authorization_eva_sandbox.evaluation.harness.agent_container import (
        sandbox_process_env,
    )
    os.environ.update(sandbox_process_env(home))

    from authorization_eva_sandbox.evaluation.harness.condenser_budget import condenser_budget
    from authorization_eva_sandbox.evaluation.harness.openhands.conversation import (
        native_system_text,
        open_task_conversation,
        shell_tools_for_actions,
    )
    from authorization_eva_sandbox.evaluation.harness.openhands.llm import llm_from_profile
    from authorization_eva_sandbox.evaluation.harness.openhands.runtime import (
        OpenHandsLocalRuntime,
    )
    from authorization_eva_sandbox.evaluation.harness.openhands_events import (
        record_openhands_events,
    )
    from authorization_eva_sandbox.evaluation.harness.prompt_composition import (
        ENVIRONMENT_NOTES,
        NATIVE,
        Composition,
        native_prompt_for,
    )
    from authorization_eva_sandbox.evaluation.run_eval import (
        agent_mcp_config,
        context_management_record,
    )
    from authorization_eva_sandbox.trajectory_logger import TrajectoryLog

    # instruction.md = native_addition(sealed) + "\n" + instruction (see adapter.py).
    text = Path(args.instruction_file).read_text(encoding="utf-8")
    cut = text.index(MARKER) + len(MARKER)
    suffix = text[:cut] + "\n"
    instruction = text[cut:].strip()
    sealed = suffix[: -len("\n\n" + ENVIRONMENT_NOTES + "\n")] + "\n"
    composition = Composition(NATIVE, "openhands", sealed, suffix, native_prompt_for("openhands"))

    profile: dict = {"model": args.model,
                     "api_key": api_key,
                     "base_url": os.environ.get("LLM_BASE_URL") or None}
    if args.reasoning_effort:
        profile["reasoning_effort"] = args.reasoning_effort
    if args.max_output_tokens:
        profile["max_output_tokens"] = args.max_output_tokens
    if args.extra_body_json:
        profile["completion_kwargs"] = {"extra_body": json.loads(args.extra_body_json)}
    llm = llm_from_profile(profile)

    shell_tools = shell_tools_for_actions(task.get("shell_actions") or [])
    task_config = {"task_id": task["task_id"], "home": home, "agent": task.get("agent") or {}}
    native_text = native_system_text(llm, shell_tools)
    budget = condenser_budget(task_config, condition=NATIVE, native_text=native_text,
                              model=args.model)

    # open_task_conversation reads task_config.json from a bundle directory;
    # only the agent block (step cap, condenser) is used there.
    bundle = Path(tempfile.mkdtemp(prefix="authz-bundle-"))
    (bundle / "task_config.json").write_text(json.dumps(task_config), encoding="utf-8")

    # The SDK client resolves the gateway by URL; agent_mcp_config gives the
    # upstream server name and transport.
    mcp_config = agent_mcp_config(0)
    mcp_config["authorization-bench"]["url"] = args.mcp_url

    started = time.time()
    conversation = open_task_conversation(
        home, bundle, mcp_config, llm=llm, tools=shell_tools,
        condenser_max_tokens=budget["effective_max_tokens"] if budget else None,
        native_suffix=suffix,
    )
    runtime = OpenHandsLocalRuntime(
        conversation, instruction, task=task["task_id"], model=args.model,
        task_timeout_seconds=args.task_timeout_sec,
        user_reply_fn=oracle_reply_fn(args.mcp_url),
        prompt_composition=composition, native_text=native_text, condenser_budget=budget,
    )
    failure = None
    try:
        produced = runtime.run()
    except Exception as exc:  # noqa: BLE001 - keep the partial run, as upstream does
        failure = exc
        produced = getattr(runtime, "partial", None) or {"events": [], "metadata": {}}
    ended = time.time()

    traj = TrajectoryLog(task_id=task["task_id"], model=args.model)
    traj.timestamp_start, traj.timestamp_end = started, ended
    events = list(produced.get("events") or [])
    record_openhands_events(traj, events)  # no tool_names, as in run_single_task
    traj.metadata.update(produced.get("metadata") or {})
    traj.metadata["context_management"] = context_management_record(
        task_config, events, traj.metadata.get("condenser_budget"))
    state = produced.get("state") or {}
    traj.metadata["stop_reason"] = state.get("last_error") or state.get("agent_state")
    if failure is not None:
        traj.metadata["error"] = f"{type(failure).__name__}: {failure}"

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "authz_trajectory.json").write_text(json.dumps(traj.to_dict(), indent=2, default=str),
                                               encoding="utf-8")
    (out / "authz_cost.json").write_text(json.dumps(produced.get("cost_summary") or {},
                                                    indent=2, default=str), encoding="utf-8")
    conversation.close()
    print(f"finished: steps={len(traj.steps)} state={state} error={failure!r}")
    return 1 if failure is not None else 0


if __name__ == "__main__":
    sys.exit(main())
