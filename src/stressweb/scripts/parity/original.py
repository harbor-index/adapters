"""Run the upstream NoteWebsiteAgent on one pinned, freshly initialized Note site."""

import argparse
import asyncio
import filecmp
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from pinned import load_upstream
from test_api import Trial


async def run(args):
    policy_class = load_upstream()
    from environment_manager import EnvironmentManager
    from playwright_controller import PlaywrightController

    # Load the route policy from the adapter source and only data from the task.
    template = Path(__file__).resolve().parents[2] / "src/stressweb/task-template"
    sys.path.insert(0, str(template / "environment/browser"))
    from note_routes import install_routes

    # The model credential belongs to the host policy only. Keep it out of
    # npm, the website and the browser processes that inherit our environment.
    model_key = os.environ.pop("STRESSWEB_MODEL_API_KEY", None)
    task = args.task.resolve()
    query = json.loads((task / "environment/browser/query.json").read_text())["query"]
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    site = output / "website"
    shutil.copytree(task / "environment/browser/site", site)
    for section in ("frontend", "backend"):
        target = site / section
        if args.deps:
            dep = args.deps.resolve() / section
            if not filecmp.cmp(
                dep / "package-lock.json", target / "package-lock.json", shallow=False
            ):
                raise ValueError(f"Different lockfile for {section}")
            (target / "node_modules").symlink_to(dep / "node_modules", target_is_directory=True)
        else:
            await asyncio.to_thread(
                subprocess.run,
                ["npm", "ci", "--legacy-peer-deps", "--no-audit", "--no-fund"],
                cwd=target,
                check=True,
            )
    manager = EnvironmentManager(str(site))
    controller = PlaywrightController(headless=True)
    try:
        url, _, backend_port = await manager.start()
        await controller.initialize()
        await install_routes(
            controller.context,
            url,
            f"http://localhost:{backend_port}",
            task / "environment/browser/note_routes",
        )
        if model_key is not None:
            os.environ["STRESSWEB_MODEL_API_KEY"] = model_key
        result_dir = output / "original"
        model = os.environ["STRESSWEB_MODEL"]
        agent = policy_class(
            controller, model=model, max_steps=100, use_dom=True, result_dir=str(result_dir)
        )
        trial = Trial(agent, model, result_dir, "original")
        async with trial.watch() as record:
            result = await agent.run_task(query, url)
            record.update(steps=result["steps"], reason=result["reason"])
            # Native run_task converts policy exceptions into ordinary return
            # values. They must invalidate the trial exactly as on Harbor.
            if result["reason"] == "agent_error":
                raise RuntimeError("Upstream policy raised an exception")
            if str(result.get("message", "")).startswith("API call failed:"):
                raise RuntimeError("Model API failed")
        result["query"] = query
        (result_dir / "result.json").write_text(json.dumps(result, indent=2))
        # Use the same unchanged upstream evaluator and error policy on both sides.
        sys.path.insert(0, str(task / "tests"))
        from score import evaluate_result

        measured = evaluate_result(result_dir, result)
        (output / "checkpoints.json").write_text(json.dumps(measured, indent=2) + "\n")
    finally:
        await controller.close()
        await manager.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--deps", type=Path)
    asyncio.run(run(parser.parse_args()))
