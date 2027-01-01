"""Host-side Harbor agent for the paired MCP-only comparison.

Put this directory and the pinned upstream OpticsLab checkout on PYTHONPATH.
The upstream package and adapter package share a name, so run this with the
Harbor CLI environment, separate from the task generator's virtualenv.
Only the host needs OPTICSLAB_BASE_URL and OPTICSLAB_API_KEY.
"""

import asyncio
import hashlib
import json
import os
import re
import shlex
import tempfile
import tomllib
from pathlib import Path
from types import FunctionType

from harbor.agents.base import BaseAgent
from harbor.agents.capabilities import AgentCapabilities
from harbor.agents.installed.base import ApiError, ApiRateLimitError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from opticslab import eval_runner, openai_shim

# OpticsLab ef94a411ea5a34fe22cf9639aee6c8acdbd64bc8.
PINS = {
    eval_runner: "b061ce7ab3e7de780edef29ea32f494483de9ede5a7ff5485257570dc0896a09",
    openai_shim: "51a48e9f0af19891a48839845dc7dbacb5c7d2da0c13b72660816861250dd094",
}


class LabTransport:
    """Map the three native eval_runner endpoints onto one live stdio lab."""

    def __init__(self, env: BaseEnvironment):
        self.env = env
        self.loop = asyncio.get_running_loop()
        self.finish = {}
        self.summary = {"ok": True, "submitted": False}

    async def rpc(self, request, timeout=240):
        # The tool name and its arguments are data passed on stdin. The model
        # cannot choose the shell command, the working directory or the user.
        line = shlex.quote(json.dumps(request, allow_nan=False))
        response = await self.env.exec(
            f"printf '%s\\n' {line} | /usr/local/bin/opticslab-client",
            timeout_sec=int(timeout),
            user="scientist",
        )
        if response.return_code:
            raise RuntimeError("Lab client failed")
        reply = json.loads(response.stdout)
        if reply.get("id") != request["id"] or "error" in reply:
            raise RuntimeError("Lab protocol error")
        return reply

    async def start(self):
        brief = await self.rpc(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "lab_task_brief", "arguments": {}},
            }
        )
        task = json.loads(brief["result"]["content"][0]["text"])
        listing = await self.rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.start_response = {
            "session_id": "active",
            "system_prompt": task["system_prompt"],
            "user_prompt": task["user_prompt"],
            "tools": [
                t for t in listing["result"]["tools"] if t["name"] != "lab_task_brief"
            ],
            "max_turns": 80,
        }
        # Read the upstream ID on the host only. It is the simulator seed,
        # so it must never enter a tool response or a model message.
        config = self.env.environment_dir.parent / "task.toml"
        self.task_id = tomllib.loads(config.read_text())["metadata"]["upstream_id"]
        if not re.fullmatch(r"T(?:7|8|10|19)_[0-9]+", self.task_id):
            raise ValueError("Invalid OpticsLab task metadata")

    def dispatch(self, url, payload, headers=None, timeout=240):
        if url == "/api/session/start":
            return self.start_response
        if url == "/api/session/active/finish":
            self.finish = payload
            return self.summary
        if url != "/mcp/active" or payload["method"] != "tools/call":
            raise ValueError("Unrecognized lab request")
        future = asyncio.run_coroutine_threadsafe(self.rpc(payload, timeout), self.loop)
        reply = future.result(timeout + 5)
        if payload["params"]["name"] == "submit" and not reply["result"].get("isError"):
            # In stdio the native service finalizes on submit. Preserve HTTP's
            # short acknowledgement. The model never sees the scoring summary.
            content = reply["result"]["content"]
            # The lab finalizes only once, even if a turn contains two submits.
            if not self.summary.get("submitted"):
                self.summary = json.loads(content[0]["text"])["score_summary"]
            content[0]["text"] = json.dumps({"ok": True, "submitted": True})
        return reply

    def run(self, model, directory, state):
        # Bind the transport only in this trial. Concurrent agents share no
        # mutable globals and run the pinned model loop without code changes.
        fn = eval_runner._run_one_task
        run = FunctionType(fn.__code__, {**fn.__globals__, "_http_json": self.dispatch})
        return run(
            server_url="",
            task={"task_id": self.task_id, "prefix": self.task_id.split("_")[0]},
            run_tag="harbor",
            runs_dir=directory,
            model=model,
            base_url=os.environ["OPTICSLAB_BASE_URL"],
            api_key=os.environ["OPTICSLAB_API_KEY"],
            temperature=None,
            max_tokens=None,
            reasoning_effort=None,
            extra_headers={},
            server_headers={},
            timeout_sec=2400,
            state=state,
        )


class OpticsLabAgent(BaseAgent):
    # Harbor 0.23 rejects unknown capability fields. 0.32 checks this one.
    if "mcp_servers" in AgentCapabilities.model_fields:
        capabilities = AgentCapabilities(mcp_servers=True)

    @staticmethod
    def name():
        return "opticslab-eval"

    def version(self):
        return "0.3.0"

    async def setup(self, environment: BaseEnvironment):
        if len(self.mcp_servers) != 1:
            raise ValueError("Expected one OpticsLab MCP server")
        server = self.mcp_servers[0]
        if (
            server.name != "opticslab"
            or server.transport != "stdio"
            or server.command != "/usr/local/bin/opticslab-client"
            or server.args
        ):
            raise ValueError("Unsupported OpticsLab MCP configuration")
        for module, digest in PINS.items():
            if hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest() != digest:
                raise RuntimeError("Use the pinned upstream OpticsLab checkout")
        if not self.model_name or not all(
            os.getenv(k) for k in ("OPTICSLAB_BASE_URL", "OPTICSLAB_API_KEY")
        ):
            raise ValueError(
                "Configure the model, OPTICSLAB_BASE_URL and OPTICSLAB_API_KEY"
            )

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ):
        transport = LabTransport(environment)
        await transport.start()
        state = eval_runner._RunState()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                result = await asyncio.to_thread(
                    transport.run, self.model_name, Path(tmp), state
                )
            finally:
                state.stop.set()
        status = result["status"]
        if status != "scored":
            # Harbor classifies rewards by exception type. Only upstream's
            # pre-submission provider failures invalidate the attempt.
            error = {
                "rate_limited": ApiRateLimitError,
                "discarded": ApiError,
            }.get(status, RuntimeError)
            raise error(f"OpticsLab episode failed ({status})")
        usage = transport.finish["usage"]
        context.n_input_tokens = usage["prompt_tokens"]
        context.n_output_tokens = usage["completion_tokens"]
        context.n_cache_tokens = usage["cached_tokens"]
        context.metadata = {
            "task_id": transport.task_id,
            "num_turns": transport.finish["num_turns"],
            "submitted": result["submitted"],
        }
