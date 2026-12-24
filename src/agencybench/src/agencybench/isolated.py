"""Host relay. The worker image is built entirely before agent output is received."""
import asyncio
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

from .adapter import AgencyBenchAdapter
from .pins import check_sources


class AgentOutputError(RuntimeError):
    """An evaluated turn stopped. Harbor must still grade the available files."""


class InvalidWorkspace(AgentOutputError):
    """The current workspace cannot be safely replayed."""


def build_worker(spec, upstream):
    if not spec.implemented:
        raise ValueError(f"Unsupported task: {spec.task_id}")
    check_sources(spec.scenario_id, upstream)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        AgencyBenchAdapter._populate_environment(spec, upstream, root)
        package = root / "agencybench"
        package.mkdir()
        for name in ("__init__", "stage_worker", "controller", "registry", "sandbox_io", "verifier"):
            shutil.copyfile(Path(__file__).with_name(name + ".py"), package / (name + ".py"))
        scenario = root / "scenario"
        scenario.mkdir()
        for name in ("eval_task.py", "description.json"):
            shutil.copyfile(upstream / name, scenario / name)
        for name in ("source", "desktop", "workspace"):
            if (root / name).is_dir():
                shutil.move(root / name, scenario / name)
        dockerfile = root / "Dockerfile"
        base = dockerfile.read_text().split("WORKDIR /workspace")[0]
        dockerfile.write_text(base + """
WORKDIR /opt
COPY agencybench/ /opt/agencybench/
COPY scenario/ /opt/scenario/
""")
        image = subprocess.check_output(["docker", "build", "-q", str(root)], text=True).strip()
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
            raise RuntimeError("Expected a local Docker image digest")
        return image


async def run_isolated(spec, upstream, transport, attempts):
    image = await asyncio.to_thread(build_worker, spec, upstream)
    name = "agencybench-stage-" + uuid.uuid4().hex
    proc = await asyncio.create_subprocess_exec(
        "docker", "run", "--rm", "--name", name, "--network=none", "--memory=4g",
        "--pids-limit=256", "--security-opt=no-new-privileges", "-i", image,
        "python3", "-m", "agencybench.stage_worker", spec.task_id, str(attempts),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, limit=128 * 1024**2,
    )
    try:
        while True:
            line = await proc.stdout.readline()
            if not line:
                raise RuntimeError(f"Stage worker stopped without snapshots ({await proc.wait()})")
            request = json.loads(line)
            if "checkpoint" in request:
                await transport.upload_archive(request["checkpoint"], "/tmp/.agencybench_stages")
                continue
            if "invalid_workspace" in request:
                raise InvalidWorkspace("Invalid stage workspace")
            if "stages" in request:
                if await proc.wait():
                    raise RuntimeError("Stage worker failed")
                await transport.upload_archive(request["stages"], "/tmp/.agencybench_stages")
                return
            reply = await transport.exchange(**request)
            proc.stdin.write(json.dumps(reply).encode() + b"\n")
            await proc.stdin.drain()
    except InvalidWorkspace:
        await transport.checked("touch /tmp/.agencybench_stages/invalid_workspace")
        raise
    finally:
        if proc.returncode is None:
            await asyncio.to_thread(subprocess.run, ["docker", "rm", "-f", name],
                                    capture_output=True, timeout=20)
            await proc.wait()
