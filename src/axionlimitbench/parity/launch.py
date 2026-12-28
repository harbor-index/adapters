import asyncio
import os
import subprocess
from pathlib import Path

import modal

from modal_relay import modal_relay
from settings import (
    HOME,
    IDS,
    MODEL,
    PINS,
    URL,
    VERSION,
    gateway,
    memory_for,
    patched_driver,
)

app = modal.App("axionlimitbench-parity")


async def upstream(repo, task, dest, run):
    aid = task.name.replace("-", ".")
    digest = PINS[aid]["sha256"]
    driver = dest / "run_agent.py"
    dest.mkdir(parents=True)
    driver.write_text(patched_driver(repo))
    src = task / "environment"
    image = modal.Image.from_dockerfile(src / "Dockerfile", context_dir=src)
    box = await modal.Sandbox.create.aio(
        "sleep",
        "infinity",
        app=app,
        image=image,
        cpu=(2, 2),
        memory=memory_for(task.name, run),
        timeout=2600,
        idle_timeout=350,
    )

    async def execute(command, seconds, env=None):
        process = await box.exec.aio("bash", "-lc", command, timeout=seconds, env=env)
        _, _, rc = await asyncio.gather(
            process.stdout.read.aio(), process.stderr.read.aio(), process.wait.aio()
        )
        if rc:
            raise RuntimeError(f"Sandbox command exited with code {rc}")

    try:
        await execute(
            "set -euo pipefail; mkdir -p /bench/baselines/agent_claude_code /bench/docs /pdf; "
            f"cp /app/paper.pdf /pdf/{aid}.pdf; echo '{digest}  /pdf/{aid}.pdf' | sha256sum -c -; "
            f"curl -fsSL https://downloads.claude.ai/claude-code-releases/bootstrap.sh | bash -s -- {VERSION}; "
            f"~/.local/bin/claude --version | grep -F {VERSION}",
            280,
        )
        await box.filesystem.copy_from_local.aio(
            driver, "/bench/baselines/agent_claude_code/run_agent.py"
        )
        await box.filesystem.copy_from_local.aio(repo / "docs/TASK.md", "/bench/docs/TASK.md")
        async with modal_relay(box, dest / "route.jsonl"):
            command = (
                "export PATH=$HOME/.local/bin:$PATH; cd /bench; "
                "python3 baselines/agent_claude_code/run_agent.py --claude-bin $HOME/.local/bin/claude "
                f"--outdir /predictions --ids {aid} --pdf-cache /pdf --transport api --api-key-file /dev/null "
                f"--workers 1 --model {MODEL} > /tmp/driver.txt 2>&1"
            )
            try:
                await execute(command, 2020, {"AXLB_API_KEY": "relay"})
            finally:
                await box.filesystem.copy_to_local.aio("/tmp/driver.txt", dest / "driver.log")
            for name in ("run.json", aid + ".json", aid + ".events.jsonl"):
                await box.filesystem.copy_to_local.aio("/predictions/" + name, dest / name)
    finally:
        await box.terminate.aio()


def harbor(task, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE_"))}
    env.update(
        ANTHROPIC_API_KEY="relay",
        HARBOR_TELEMETRY="0",
        PYTHONPATH=str(HOME),
        LITELLM_LOCAL_MODEL_COST_MAP="True",
    )
    subprocess.run(
        [
            "harbor",
            "run",
            "-p",
            str(task),
            "-a",
            "axion_modal_agent:AxionModalClaude",
            "-m",
            MODEL,
            "--sm",
            "--base-url",
            URL,
            "--allow-agent-host",
            "arxiv.org",
            "--ak",
            "version=" + VERSION,
            "-e",
            "modal",
            "--ek",
            "sandbox_timeout_secs=3600",
            "--ek",
            "sandbox_idle_timeout_secs=480",
            "--ek",
            "app_name=axlb-parity-harbor",
            "--delete",
            "--max-retries",
            "0",
            "--jobs-dir",
            str(dest.parent),
            "--job-name",
            dest.name,
            "-n",
            "1",
        ],
        env=env,
        check=True,
    )


@app.local_entrypoint()
def main(key: str, side: str, run: int):
    if key not in IDS or run not in (1, 2, 3) or side not in ("original", "harbor"):
        raise ValueError("Expected a parity task ID, side original or harbor, and run 1, 2 or 3")
    gateway()
    task = Path(os.environ["PARITY_TASKS"]).resolve() / key
    dest = Path(os.environ["PARITY_OUTPUT"]).resolve() / f"run{run}" / side / key
    if dest.exists():
        raise FileExistsError(dest)
    if side == "original":
        asyncio.run(upstream(Path(os.environ["UPSTREAM"]).resolve(), task, dest, run))
    else:
        harbor(task, dest)
