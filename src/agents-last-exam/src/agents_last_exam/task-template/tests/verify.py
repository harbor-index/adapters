"""Run the unmodified ALE evaluator on the Windows guest after the agent exits."""

import asyncio
import importlib
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


class GuestSession:
    """The two KiCad tasks use only local file operations and KiCad CLI commands."""

    @property
    def interface(self):
        return self

    async def create_dir(self, path):
        Path(path).mkdir(parents=True, exist_ok=True)

    async def write_file(self, path, text):
        Path(path).write_text(text, encoding="utf-8", newline="")

    async def read_bytes(self, path):
        return Path(path).read_bytes()

    async def file_exists(self, path):
        return Path(path).is_file()

    async def directory_exists(self, path):
        return Path(path).is_dir()

    async def run_command(self, command, check=False):
        # _find_output_pcb quotes the script for the ALE shell. CreateProcess
        # does not remove PowerShell single quotes; pass that script as one arg.
        prefix = "powershell -NoProfile -Command '"
        if command.startswith(prefix) and command.endswith("'"):
            command = [
                "powershell",
                "-NoProfile",
                "-Command",
                command[len(prefix) : -1].replace("''", "'"),
            ]
        return subprocess.run(
            command, capture_output=True, text=True, errors="replace", check=check
        )


def load_task():
    # -I -S keeps agent-installed packages and the working directory off sys.path.
    sys.path.insert(0, str(HERE))
    spec = json.loads((HERE / "case.json").read_text(encoding="utf-8"))
    os.environ.update(REMOTE_ROOT_DIR=spec["root"], REMOTE_OUTPUT_DIR="output")
    task = importlib.import_module(f"tasks.engineering.{spec['name']}.main")
    (config,) = task.load()
    if spec["references"]:
        reference = HERE / "reference"
        for entry in spec["references"]:
            file = reference / entry
            if not file.is_file() or not file.stat().st_size:
                raise FileNotFoundError(f"Missing ALE verifier input: {entry}")
        config.metadata.update(
            reference_project_dir=str(reference / "gold_project"),
            reference_outputs_dir=str(reference / "expected_outputs"),
        )
    return task, config


def main():
    task, config = load_task()
    if sys.argv[1:] == ["--instruction"]:
        sys.stdout.buffer.write(config.description.encode("utf-8"))
        return
    with tempfile.TemporaryDirectory() as tmp:
        task.EVAL_TMP_DIR = tmp
        (score,) = asyncio.run(task.evaluate(config, GuestSession()))
    if not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError(f"Invalid ALE score: {score!r}")
    logs = Path("C:/logs/verifier")
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "reward.txt").write_text(f"{score}\n", encoding="ascii")


if __name__ == "__main__":
    main()
