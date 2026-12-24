"""Harbor 0.26 custom agent using the same pinned CoT@1 trial runner."""
import asyncio
import json
import math
import os
from pathlib import Path
import shlex
import threading

from harbor.agents.base import BaseAgent

from .adapter import REVISION, TASKS
from .parity import ChatCompletions, ToolIO, load_chain, run_trial
from .runtime import Budget, COLLECT_TIMEOUT_SEC, InfrastructureFailure


async def controller_state(environment, state, remaining=None):
    """Write only through the trusted broker service, outside the agent API."""
    script = ("import json, pathlib, sys, time; "
              "p=pathlib.Path('/stb-trace/controller.json'); p.parent.mkdir(parents=True,exist_ok=True); "
              "s=json.loads(sys.argv[1]); "
              "old=json.loads(p.read_text()) if p.exists() else {}; "
              "s['deadline_monotonic']=time.monotonic()+float(sys.argv[2]) if s['execution_status']=='running' "
              "else old.get('deadline_monotonic',time.monotonic()); "
              "t=p.with_suffix('.tmp'); t.write_text(json.dumps(s)); t.replace(p)")
    command = shlex.join(["python", "-c", script, json.dumps(state), str(remaining or 0)])
    result = await environment.service_exec(command, service="broker", timeout_sec=COLLECT_TIMEOUT_SEC)
    if result.return_code != 0:
        raise InfrastructureFailure("controller_status_write")


class StableToolBenchParityAgent(BaseAgent):
    def __init__(self, *args, upstream_dir=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.upstream_dir = Path(upstream_dir or os.environ["STB_UPSTREAM_DIR"])

    @staticmethod
    def name():
        return "stabletoolbench-cot"

    def version(self):
        return REVISION

    async def setup(self, environment):
        load_chain(self.upstream_dir)  # Fail before any model call if the pin is absent.

    async def run(self, instruction, environment, context):
        # Original query and schemas come from the trusted generated broker;
        # the CLI-oriented instruction wrapper must not change native prompts.
        listed = await environment.exec("stb-tool list", timeout_sec=30)
        if listed.return_code != 0:
            raise RuntimeError("Could not read StableToolBench tools")
        metadata = json.loads(listed.stdout)
        if metadata["query_id"] not in TASKS:
            raise ValueError("Only the five proposed parity tasks are supported")
        cancel = threading.Event()
        budget = Budget()
        loop = asyncio.get_running_loop()
        pending = []

        def turn(message):
            if cancel.is_set():
                raise InterruptedError("Trial cancelled")
            remaining = budget.remaining()
            command = "stb-tool turn " + shlex.quote(json.dumps(message))
            future = asyncio.run_coroutine_threadsafe(
                environment.exec(command, timeout_sec=math.ceil(remaining) + 5), loop)
            pending.append(future)
            if cancel.is_set():
                future.cancel()
            try:
                result = future.result(timeout=remaining + 10)
                if result.return_code != 0:
                    raise InfrastructureFailure("broker_transport")
                budget.remaining()
                return json.loads(result.stdout)
            finally:
                pending.remove(future)

        await controller_state(environment, {"query_id": metadata["query_id"],
                                              "execution_status": "running"}, budget.remaining())
        try:
            model_name = self.model_name or os.getenv("STB_AGENT_MODEL")
            if os.getenv("STB_AGENT_MODEL") and model_name != os.environ["STB_AGENT_MODEL"]:
                raise ValueError("Harbor model and STB_AGENT_MODEL must match exactly")
            model = ChatCompletions(model_name, os.getenv("STB_AGENT_BASE_URL"),
                                    os.getenv("STB_AGENT_KEY"), cancel)
        except Exception:
            await controller_state(environment, {"query_id": metadata["query_id"],
                "execution_status": "infrastructure_failure", "failure_kind": "controller_configuration"})
            raise
        io = ToolIO(metadata, turn, budget)
        output = self.logs_dir / "parity"
        try:
            record = await asyncio.wait_for(asyncio.to_thread(
                run_trial, self.upstream_dir, model, io, output, "harbor", metadata["query_id"]),
                timeout=budget.remaining())
            context.metadata = record
            context.n_input_tokens = model.usage["prompt_tokens"]
            context.n_output_tokens = model.usage["completion_tokens"]
        except asyncio.TimeoutError:
            model.failure_kind_override = "trial_timeout"
            raise
        finally:
            cancel.set()
            for future in list(pending):
                future.cancel()
            state = {"query_id": metadata["query_id"], "execution_status": "infrastructure_failure",
                     "failure_kind": getattr(model, "failure_kind_override", "controller_incomplete")}
            path = output / "run.json"
            if path.exists():
                saved = json.loads(path.read_text())
                if saved.get("execution_status") in ("completed", "infrastructure_failure"):
                    state.update({key: saved.get(key) for key in ("execution_status", "failure_kind", "attempt_id")})
            await controller_state(environment, state)
