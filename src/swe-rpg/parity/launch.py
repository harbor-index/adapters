import os
import subprocess
from pathlib import Path

import modal

from settings import HOME, IDS, MODEL, URL, VERSION, gateway, inputs

app = modal.App("swe-rpg-paired")


def original(key, task, dest):
    import argparse

    row = inputs()[key]
    import run_agent as ra
    import run_agent_modal as rm

    if ra.build_instruction(row) != (task / "instruction.md").read_text():
        raise ValueError("Mismatched instruction")
    args = argparse.Namespace(
        agent="claude-code",
        model=MODEL,
        agent_env=["CLAUDE_CODE_SUBAGENT_MODEL=" + MODEL],
        cpus=4,
        memory="8g",
        agent_timeout=3600,
        run_timeout=7200,
        claude_code_version=VERSION,
    )
    dest.mkdir(parents=True)
    result = dict(instance_id=row["instance_id"], agent="claude-code", resolved=False)
    result.update(rm.run_agent(app, row, args, dest))
    rm.ed.atomic_write_json(dest / "agent-record.json", result)
    print("agent", result["agent_status"], result["patch_collected"], flush=True)
    if result["patch_collected"]:
        result.update(rm.score(app, row, args, dest))
    rm.ed.atomic_write_json(dest / "result.json", result)
    if not result["patch_collected"] or result["agent_status"] not in ("finished", "timeout"):
        raise RuntimeError("agent incomplete")


def harbor(key, task, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "HARBOR_TELEMETRY": "0",
        "PYTHONPATH": str(HOME),
        "LITELLM_LOCAL_MODEL_COST_MAP": "True",
    }
    args = [
        "harbor",
        "run",
        "-p",
        str(task),
        "-a",
        "swe_agent:SweModalClaude",
        "-m",
        MODEL,
        "--sm",
        "--base-url",
        URL,
        "--ak",
        "version=" + VERSION,
        "-e",
        "modal",
        "--ek",
        "sandbox_timeout_secs=9600",
        "--ek",
        "sandbox_idle_timeout_secs=1200",
        "--ek",
        "app_name=swerpg-parity-harbor",
        "--delete",
        "--max-retries",
        "0",
        "--jobs-dir",
        str(dest.parent),
        "--job-name",
        dest.name,
        "-n",
        "1",
    ]
    subprocess.run(args, env=env, check=True)


@app.local_entrypoint()
def main(key: str, side: str, run: int):
    if key not in IDS or run not in (1, 2, 3) or side not in ("original", "harbor"):
        raise ValueError("Expected a parity task, original or harbor, and run 1, 2 or 3")
    gateway()
    task = Path(os.environ["PARITY_TASKS"]).resolve() / key
    dest = Path(os.environ["PARITY_OUTPUT"]).resolve() / f"trial{run}" / side / key
    if dest.exists():
        raise FileExistsError(dest)
    for name in list(os.environ):
        if name.startswith(("ANTHROPIC_", "CLAUDE_")):
            os.environ.pop(name)
    os.environ.update(ANTHROPIC_API_KEY="relay", ANTHROPIC_BASE_URL=URL)
    if side == "original":
        original(key, task, dest)
    else:
        harbor(key, task, dest)
