"""Run each calculation in a fresh Docker container, on either side of parity."""

import asyncio
import json
import os
import re
import subprocess


def calculator_image():
    image = os.environ.get("WWB_CALCULATOR_IMAGE", "")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ValueError("Set WWB_CALCULATOR_IMAGE to the local calculator image ID")
    return image


# Only this fixed shell script runs in the container. The program and public
# observations arrive on stdin. No host paths, model credentials or task network.
_SCRIPT = """
timeout -k 1 44 python -I - >/tmp/output 2>&1
rc=$?
printf '%d\\n' "$rc"
head -c 16000 /tmp/output
"""


async def calculate(code, observations):
    inputs = [{"mask": key, "utility": value} for key, value in observations.items()]
    program = f"observations = {json.dumps(inputs)}\n{code}\n"
    command = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=64",
        "--memory=2g",
        "--ulimit=cpu=30:30",
        "--ulimit=fsize=2000000:2000000",
        "--tmpfs=/tmp:rw,noexec,nosuid,size=16m",
        calculator_image(),
        "sh",
        "-c",
        _SCRIPT,
    ]
    result = await asyncio.to_thread(
        subprocess.run,
        command,
        input=program.encode(),
        capture_output=True,
        # Docker startup/teardown can stall on a busy machine. This watchdog
        # is external to the container's unchanged 30 CPU / 45 wall limits.
        timeout=240,
        check=True,
    )
    rc, output = result.stdout.split(b"\n", 1)
    return {"output": output.decode(errors="replace"), "exit_code": int(rc)}
