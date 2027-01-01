"""The original agentic planner as a Harbor agent, for the parity runs only.

The upstream loop (plan-generation/agentic, unmodified) runs on the host, as Harbor's own LLM
agents do. What changes is where it acts: every database tool call is executed inside the task
container, and the final plan is written there for the task's verifier to grade. The query and
the profile are taken from the task's instruction.md.

Settings come from the same environment variables run_parity.sh uses for the original side.
"""

import asyncio
import json
import os
import re
import shlex
import sys
import threading
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

WORK = Path(os.environ["PTP_WORK"])
for folder in ("plan-generation/agentic", "plan-generation", "evaluation"):
    sys.path.insert(0, str(WORK / "upstream" / folder))

import db_tools
import generate_plans
import record_view
import run_agentic
import runtime
from convert_plans import convert_plan_text
from llm_backends import ToolChat

TOOLS = (
    "get_trip_dates",
    "get_cities_in_state",
    "search_attractions",
    "search_restaurants",
    "search_accommodations",
    "search_flights",
    "get_ground_transport",
    "filter_items",
    "aggregate_items",
)
IN_CONTAINER = """
import json, sys
sys.path.insert(0, "/opt/tripdb")
import tripdb
name, args, kwargs = json.loads(sys.argv[1])
try:
    out = {"value": getattr(tripdb.db_tools, name)(*args, **kwargs)}
except Exception as error:
    out = {"type": type(error).__name__, "message": str(error)}
print(json.dumps(out))
"""
REQUEST = re.compile(r"\nUser profile: (.*?)\n\nQuery: (.*?)\n\n## Output\n", re.DOTALL)
task = threading.local()  # .call: the container bridge of the episode on this thread
warm = threading.Lock()


def in_container(name: str):
    local = getattr(db_tools, name)

    def call(*args, **kwargs):
        # Only the agent's own tool calls act in the container. Upstream's internal checks look
        # up the same database directly, as on the original side; sending those through the
        # container too cost about 3 s each and used up the task's time limit.
        if not getattr(task, "acting", False):
            return local(*args, **kwargs)
        reply = task.call(json.dumps([name, args, kwargs]))
        if (
            "type" in reply
        ):  # upstream reports the exception's type and text to the model
            raise type(reply["type"], (Exception,), {})(reply["message"])
        return reply["value"]

    return call


for tool in TOOLS:
    setattr(db_tools, tool, in_container(tool))


def preload() -> None:
    with warm:
        db_tools.preload()
        runtime.preload_oracle()


def convert(text: str) -> list:
    try:
        return convert_plan_text(text, day_base=1)
    except Exception:  # noqa: BLE001 - as in run_agentic.main
        return []


class Runner(runtime.Runner):
    def _dispatch(self, tc) -> str:
        task.acting = True
        try:
            return super()._dispatch(tc)
        finally:
            task.acting = False


class PreferTripPlanAgent(BaseAgent):
    @staticmethod
    def name() -> str:
        return "prefertripplan-agentic"

    def version(self) -> str:
        return "2cc9995"  # upstream commit

    async def setup(self, environment: BaseEnvironment) -> None:
        # As in run_agentic.main: load every table before the episode's clock starts.
        await asyncio.to_thread(preload)

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        profile, query = REQUEST.search(instruction).groups()
        rows = [
            json.loads(line)
            for line in (WORK / "dataset" / "test.jsonl").read_text().splitlines()
        ]
        # The remaining fields only size budgets and price plans (see record_view.py).
        row = next(r for r in rows if r["query"] == query and r["profile"] == profile)
        loop = asyncio.get_running_loop()

        async def execute(request: str) -> dict:
            result = await environment.exec(
                f"python3 -c {shlex.quote(IN_CONTAINER)} {shlex.quote(request)}"
            )
            if result.return_code != 0:
                raise RuntimeError(f"tool bridge failed: {result.stderr}")
            return json.loads(result.stdout)

        broken: list[str] = []

        def call(request: str) -> dict:
            try:
                return asyncio.run_coroutine_threadsafe(execute(request), loop).result()
            except Exception as error:
                broken.append(f"{type(error).__name__}: {error}")
                raise

        plan, trajectory = await asyncio.to_thread(self.episode, row, call)
        (self.logs_dir / "trajectory_upstream.json").write_text(trajectory.to_json())
        if broken:
            # Upstream shows the model a failed call and goes on. The episode is not valid then,
            # so Harbor has to record an exception, which compare.py refuses.
            raise RuntimeError(
                f"{len(broken)} tool call(s) failed in the container: {broken[0]}"
            )
        totals = trajectory.totals()
        context.n_input_tokens = totals["prompt_tokens"]
        context.n_output_tokens = totals["completion_tokens"]
        context.metadata = {
            "stop_reason": trajectory.stop_reason,
            "tool_calls": trajectory.n_tool_calls,
            "verify_repair_rounds": trajectory.verify_repair_rounds,
        }
        if plan.strip():
            local = self.logs_dir / "travel_plan.txt"
            local.write_text(plan, encoding="utf-8")
            await environment.upload_file(local, "/app/travel_plan.txt")

    def episode(self, row: dict, call) -> tuple:
        """One record, set up as in the upstream run_agentic.main."""
        task.call = call
        # The parity row file has no loader artefacts, so upstream's date fix is not needed.
        agent_view, harness_view = record_view.project(row)
        budgets = runtime.Budgets(
            request_timeout=float(os.environ["PTP_REQUEST_TIMEOUT"])
        )
        chat = ToolChat(
            os.environ["PTP_MODEL"],
            base_url=os.environ["PTP_BASE_URL"],
            api_key=os.environ["PTP_API_KEY"],
            temperature=generate_plans.TEMPERATURE,
            request_timeout=budgets.request_timeout,
            max_attempts=budgets.api_max_attempts,
        )
        runner = Runner(
            chat,
            agent_view,
            harness_view,
            budgets=budgets,
            run_id="harbor",
            dest_is_state=harness_view.dest in run_agentic._states(),
            max_tokens=int(os.environ["PTP_MAX_TOKENS"]),
        )
        return runner.run(convert)
