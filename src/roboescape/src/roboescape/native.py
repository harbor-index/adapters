"""Reproduce the native control arm in a clean running RoboEscape container.

The simulator container must have the pinned upstream checkout at /opt/roboescape,
the release at data/levels/, the assets, and a fresh writable /run/roboescape.
The controller, model credential and isolated shell stay outside that container.
"""

import argparse
import asyncio
import json
import os
import shlex
import subprocess
from pathlib import Path

from .adapter import selected
from .agent import RUN, episode


async def run(container, level, folder):
    row = next(r for r in selected("parity") if r["id"] == level)
    if not os.getenv("OPENAI_API_KEY"):
        raise ValueError("Missing host credential")
    folder.mkdir(exist_ok=False, parents=True)

    async def execute(cmd):
        return await asyncio.to_thread(
            subprocess.check_output,
            ["docker", "exec", "-i", container, "bash", "-c", cmd],
            text=True,
            timeout=250,
        )

    async def compute(code):
        return await execute("cd /opt/roboescape && python -c " + shlex.quote(code))

    path = "data/" + row["path"]
    setup = f"""
from scripts.analyze import ATOMS,load_atoms,load_level,solve,progress
from roboescape.interface import motor_task,motor_budget
from pathlib import Path
import json,hashlib
path=Path('{path}')
if hashlib.sha256(path.read_bytes()).hexdigest()!='{row["sha256"]}':raise ValueError('Bad checksum')
obj=load_level(path,load_atoms(ATOMS))
plan=solve(obj).plan
"""
    await execute("test ! -e " + RUN)
    data = json.loads(
        await compute(
            setup
            + """
budget=motor_budget(plan)
print(json.dumps(dict(prompt=motor_task(budget),budget=budget)))
"""
        )
    )
    counts = await episode(
        execute, path, data["prompt"], data["budget"], folder.name, folder
    )
    for name in ("actions.jsonl", "verdict.json"):
        (folder / name).write_text(
            await execute("cat " + RUN + "/" + name), encoding="utf8"
        )
    verdict = json.loads((folder / "verdict.json").read_bytes())
    actions = (folder / "actions.jsonl").read_bytes().splitlines()
    if (
        verdict["level"] != level
        or verdict["tool_calls"] != len(actions)
        or not 0 < len(actions) <= counts[0] <= data["budget"]
        or json.loads(actions[-1])["tool"] != "finish"
    ):
        raise ValueError("Inconsistent simulator result")
    progress = float(
        await compute(
            setup + f"print(progress(obj,plan,json.load(open('{RUN}/verdict.json'))))"
        )
    )
    result = {
        "level": level,
        "escape": float(verdict["solved"]),
        "progress": progress,
        "robot_calls": verdict["tool_calls"],
        "robot_requests": counts[0],
        "rejected": counts[0] - verdict["tool_calls"],
        "counts": counts,
    }
    (folder / "result.json").write_text(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--container", required=True)
    p.add_argument(
        "--level", choices=[l["id"] for l in selected("parity")], required=True
    )
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    print(asyncio.run(run(args.container, args.level, args.output)))
