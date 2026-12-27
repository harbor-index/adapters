"""Host-side Harbor bridge to the pinned OS-Omni Linux planner."""

import asyncio
import json
import os
import shlex
import subprocess
from pathlib import Path
from types import SimpleNamespace

from harbor.agents.base import BaseAgent

from .adapter import UPSTREAM_REVISION

AGENT_USER = "osomni-agent"
MAX_STEPS = 300


def screen_ready(path):
    """The guest can answer /observe while the desktop is still blank."""
    from PIL import Image

    with Image.open(path) as image:
        if image.size != (1920, 1080):
            return False
        thumb = image.convert("RGB")
        thumb.thumbnail((300, 168))
        return (
            len(thumb.getcolors(100_000)) > 180 and thumb.convert("L").entropy() > 0.45
        )


def make_planner(instruction, model):
    import core
    from core.llm.llm_client import LLMClientManager
    from platforms.linux.agent.planners.reflection_pyautogui_planner import (
        ReflectionPyAutoGUIPlanner,
    )
    from platforms.linux.agent.prompt_builder import LinuxPromptBuilder

    repo = Path(core.__file__).resolve().parents[1]
    if (
        subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
        ).strip()
        != UPSTREAM_REVISION
    ):
        raise ValueError("Use the pinned OS-Omni checkout on PYTHONPATH")
    if os.environ.get("HELLOWORLD_IMAGE_HISTORY_WINDOW", "").strip() not in {"", "3"}:
        raise ValueError("The image history window must be three")
    builder = LinuxPromptBuilder(
        observation_mode="screenshot_only",
        tool_calling=False,
        action_mode="code_adapter",
    )
    system = builder.build_system_prompt(task=SimpleNamespace(goal=instruction))
    planner = ReflectionPyAutoGUIPlanner(
        llm_client=LLMClientManager.from_models_yaml(os.getenv("OS_OMNI_MODELS_YAML")),
        model_id=model,
        system_prompt=system,
        history_window=3,
    )
    return builder, planner


class OSOmniAgent(BaseAgent):
    def __init__(self, *args, **kwargs):
        if kwargs.get("model_name") in (None, "${OS_OMNI_MODEL}"):
            kwargs["model_name"] = os.environ.get("OS_OMNI_MODEL")
        kwargs["skip_model_parsing"] = True
        super().__init__(*args, **kwargs)

    @staticmethod
    def name():
        return "os-omni-gui"

    def version(self):
        return UPSTREAM_REVISION[:12]

    async def setup(self, environment):
        if not self.model_name:
            raise ValueError("Set model_name to an upstream vision model ID")

    async def run(self, instruction, environment, context):
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        screen = "/workspace/observation.png"
        ready = self.logs_dir / "ready.png"
        for _ in range(60):
            shot = await environment.exec(
                command=f"os-omni-computer screenshot --output {screen}",
                timeout_sec=150,
                user=AGENT_USER,
            )
            if shot.return_code == 0:
                await environment.download_file(screen, ready)
                if screen_ready(ready):
                    break
            await asyncio.sleep(10)
        else:
            raise RuntimeError("Display did not finish rendering")
        builder, planner = make_planner(instruction, self.model_name)
        context.metadata = {"upstream": UPSTREAM_REVISION, "steps": 0, "stop": "limit"}
        for step in range(1, MAX_STEPS + 1):
            context.metadata["steps"] = step
            shot = await environment.exec(
                command=f"os-omni-computer screenshot --output {screen}",
                timeout_sec=150,
                user=AGENT_USER,
            )
            if shot.return_code != 0:
                raise RuntimeError(f"Screenshot failed: {shot.stderr}")
            info = json.loads(shot.stdout)
            if (info["width"], info["height"]) != (1920, 1080):
                raise RuntimeError("Expected 1920x1080 desktop")
            local = self.logs_dir / f"step-{step:03}.png"
            await environment.download_file(screen, local)
            if not local.is_file() or local.stat().st_size == 0:
                raise RuntimeError("Missing screenshot after transfer")
            prompt = builder.build_step_prompt(
                observation=SimpleNamespace(width=1920, height=1080)
            )
            decision = await asyncio.to_thread(
                planner.decide, prompt, images=[str(local)], timeout_seconds=180
            )
            if not decision.parse_success:
                # Some transports return this as a successful text completion.
                # A denied request must not consume the episode's action budget.
                if (
                    " ".join(decision.raw_response.casefold().split()).rstrip(".!")
                    == "upgrade your plan to continue"
                ):
                    context.metadata["stop"] = "provider_error"
                    raise RuntimeError(
                        "Provider rejected the request: plan unavailable"
                    )
                if decision.error != "missing_python_code_block" and not str(
                    decision.error
                ).startswith("syntax_error"):
                    raise RuntimeError(f"Planner failed: {decision.error}")
                await asyncio.sleep(0.3)
                continue
            action = decision.action
            kind = action["type"]
            if kind in {"success", "fail"}:
                context.metadata["stop"] = kind
                return
            if kind not in {"python_code", "wait"}:
                raise ValueError(f"Unexpected action: {kind}")
            payload = {k: v for k, v in action.items() if k in {"type", "code", "ms"}}
            result = await environment.exec(
                command="os-omni-computer action " + shlex.quote(json.dumps(payload)),
                timeout_sec=135,
                user=AGENT_USER,
            )
            local.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "action": payload,
                        "exit": result.return_code,
                        "error": result.stderr,
                    },
                    indent=2,
                )
            )
            if result.return_code in (126, 127):
                raise RuntimeError(f"Action helper unavailable: {result.return_code}")
            await asyncio.sleep(0.3)
