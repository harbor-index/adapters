"""Run with Harbor 0.27.0's Python. Compare the paired agent inputs without model calls."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock

import yaml
from harbor.agents.installed.codex import Codex
from harbor.agents.installed.mini_swe_agent import MiniSweAgent
from harbor.models.task.task import Task


async def check(plan, checkout):
    job = yaml.safe_load((plan / "harbor.yaml").read_text())
    config, = job["agents"]
    gemini = config.get("import_path") == "harbor_agent:GeminiTerminal"
    mini = config.get("name") == "mini-swe-agent"
    paths = [Path(t["path"]) for t in job["tasks"]]
    sources = []
    for task in paths:
        native = yaml.safe_load((plan / task.name / "run.yaml").read_text())
        if native["model"] != config["model_name"] or job["n_attempts"] != native["n_attempts"]:
            raise ValueError(f"Model or attempt mismatch for {task.name}")
        if gemini and native.get("agent_import_path") != "native_agent:GeminiTerminal":
            raise ValueError(f"Expected a native Gemini terminal agent for {task.name}")
        if mini and native.get("agent") != "mini-swe-agent":
            raise ValueError(f"Expected a native mini-swe-agent for {task.name}")
        sources.append(Path(native["dataset_path"]) / native["task_ids"][0])
    helper = Path(__file__).resolve().parents[1] / "src/loopsbench/parity_prompts.py"
    flags = ["--gemini"] if gemini else ["--mini-swe-agent"] if mini else []
    expected = json.loads(subprocess.check_output([
        checkout / ".venv/bin/python", "-I", helper, *flags, *sources]))
    if gemini:
        for path, upstream in zip(paths, expected, strict=True):
            harbor = Task(path).instruction.encode("utf8")
            if harbor != upstream.encode("utf8"):
                raise ValueError(f"Gemini instruction differs for {path.name}")
            print(path.name, len(harbor), hashlib.sha256(harbor).hexdigest())
        return
    if mini:
        with TemporaryDirectory() as tmp:
            agent = MiniSweAgent(
                logs_dir=Path(tmp),
                model_name=config["model_name"],
                model_api_key_name=config.get("model_api_key_name"),
                **config["kwargs"],
            )
            agent.exec_as_agent = AsyncMock()
            for path, upstream in zip(paths, expected, strict=True):
                agent.exec_as_agent.reset_mock()
                await agent.run(Task(path).instruction, Mock(), Mock())
                command, = [call.kwargs["command"] for call in agent.exec_as_agent.await_args_list
                            if "mini-swe-agent " in call.kwargs["command"]]
                argv = shlex.split(command)
                task_arg = next(a for a in argv if a.startswith("--task="))
                harbor = task_arg.removeprefix("--task=").encode("utf8")
                if harbor != upstream.encode("utf8"):
                    raise ValueError(f"MiniSweAgent instruction differs for {path.name}")
                print(path.name, len(harbor), hashlib.sha256(harbor).hexdigest())
        return
    with TemporaryDirectory() as tmp:
        agent = Codex(logs_dir=Path(tmp), model_name=config["model_name"],
                      base_url=config["base_url"], **config["kwargs"])
        agent._ensure_agent_owned_dir = AsyncMock(return_value=(1000, 1000))
        agent._upload_effective_config = AsyncMock()
        agent.exec_as_root = AsyncMock()
        agent.exec_as_agent = AsyncMock()
        for path, upstream in zip(paths, expected, strict=True):
            agent.exec_as_agent.reset_mock()
            await agent.run(Task(path).instruction, Mock(), Mock())
            command, = [call.kwargs["command"] for call in agent.exec_as_agent.await_args_list
                        if "codex exec " in call.kwargs["command"]]
            argv = shlex.split(command)
            harbor = argv[argv.index("--") + 1].encode("utf8")
            if harbor != upstream.encode("utf8"):
                raise ValueError(f"Codex instruction differs for {path.name}")
            print(path.name, len(harbor), hashlib.sha256(harbor).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    asyncio.run(check(args.plan.resolve(), args.checkout.resolve()))
