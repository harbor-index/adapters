"""Run the pinned ALE evaluator in a fresh Windows verifier, never on the agent VM."""

import asyncio
import importlib
import json
import math
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOGS = Path("C:/logs/verifier")


class ScoringError(RuntimeError):
    """A broken scorer must not be counted as an agent's zero."""


def validate_score(score):
    if (
        type(score) not in (float, int)
        or not math.isfinite(score)
        or not 0 <= score <= 1
    ):
        raise ScoringError(f"Invalid ALE score: {score!r}")


def check_scorer(result):
    # Navswitch's evaluate() converts both execution failures and malformed
    # output to zero. Check the protocol here but leave the score to ALE.
    if result.returncode:
        raise ScoringError(f"Navswitch scorer exited {result.returncode}")
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ScoringError("Navswitch scorer returned non-JSON output") from exc
    if not isinstance(payload, dict) or "score" not in payload:
        raise ScoringError("Navswitch scorer returned no score")
    validate_score(payload["score"])


class GuestSession:
    """The local filesystem and command interface used by the two evaluators."""

    def __init__(self):
        self.commands = []
        self.drc_report = None

    @property
    def interface(self):
        return self

    async def create_dir(self, path):
        Path(path).mkdir(parents=True, exist_ok=True)

    async def write_file(self, path, text):
        Path(path).write_text(text, encoding="utf-8", newline="")

    async def read_bytes(self, path):
        data = Path(path).read_bytes()
        if str(path).endswith("drc_report.json"):
            self.drc_report = data
        return data

    async def file_exists(self, path):
        return Path(path).is_file()

    async def directory_exists(self, path):
        return Path(path).is_dir()

    async def run_command(self, command, check=False):
        # Only these three command forms occur at the pinned ALE revision.
        # Tokenize ALE's shell quoting, then launch directly, never via cmd.exe.
        argv = shlex.split(command)
        if argv[0] == "python":
            kind = "navswitch"
            argv[:1] = [sys.executable, "-I", "-B", "-S"]
        elif argv[:3] == ["powershell", "-NoProfile", "-Command"]:
            kind = "find_pcb"
        elif argv[:5] == [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
        ]:
            kind = "drc"
        else:
            raise ScoringError("Unexpected ALE evaluator command")
        process = await asyncio.create_subprocess_exec(
            *argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        try:
            stdout, stderr = await process.communicate()
        except asyncio.CancelledError:
            if process.returncode is None:
                process.kill()
                await process.wait()
            raise
        result = subprocess.CompletedProcess(
            argv,
            process.returncode,
            stdout.decode(errors="replace"),
            stderr.decode(errors="replace"),
        )
        self.commands.append({"stage": kind, "exit_code": result.returncode})
        if kind == "navswitch":
            check_scorer(result)
        elif kind == "find_pcb" and result.returncode:
            raise ScoringError("PCB output lookup failed")
        elif kind == "drc" and (
            result.returncode == 70
            or (result.returncode and "kicad-cli not found" in result.stderr.lower())
        ):
            # With ErrorActionPreference=Stop, Write-Error may terminate the
            # pinned wrapper before its explicit exit 70.
            raise ScoringError("KiCad CLI unavailable")
        if check:
            result.check_returncode()
        return result

    def check_drc(self):
        # ALE catches read errors itself. After a successful CLI invocation,
        # verify that a real report made it back before publishing a reward.
        for command in self.commands:
            if command["stage"] != "drc":
                continue
            if command["exit_code"]:
                # E.g. a malformed agent board can be rejected by KiCad. Keep
                # ALE's score and mark it for review, not automatic exclusion.
                command["outcome"] = "cli_rejected_input_or_failed"
                continue
            try:
                report = json.loads(self.drc_report or b"")
            except ValueError as exc:
                raise ScoringError("DRC report missing or malformed") from exc
            if not isinstance(report, dict) or not all(
                isinstance(report.get(key), list)
                for key in ("violations", "unconnected_items")
            ):
                raise ScoringError("Incomplete DRC report")
            command["outcome"] = "report_available"


def load_task():
    # -I -S excludes agent-installed packages and the working directory.
    sys.path.insert(0, str(HERE))
    from provenance import verify_reference

    spec = json.loads((HERE / "case.json").read_text(encoding="utf-8"))
    os.environ.update(REMOTE_ROOT_DIR=spec["root"], REMOTE_OUTPUT_DIR="output")
    task = importlib.import_module(f"tasks.engineering.{spec['name']}.main")
    (config,) = task.load()
    if spec["references"]:
        reference = HERE / "reference"
        for name, digest in spec["references"].items():
            verify_reference(reference, name, digest)
        config.metadata.update(
            reference_project_dir=str(reference / "gold_project"),
            reference_outputs_dir=str(reference / "expected_outputs"),
        )
    return task, config


def grade(logs):
    logs.mkdir(parents=True, exist_ok=True)
    for name in ("reward.txt", "reward.json"):
        (logs / name).unlink(missing_ok=True)
    session = GuestSession()
    record = {"status": "error", "commands": session.commands}
    try:
        task, config = load_task()
        with tempfile.TemporaryDirectory() as tmp:
            task.EVAL_TMP_DIR = tmp
            (score,) = asyncio.run(task.evaluate(config, session))
        session.check_drc()
        validate_score(score)
        record.update(status="scored", score=score)
    except Exception as exc:
        record["error"] = type(exc).__name__
        if isinstance(exc, ScoringError):
            record["reason"] = str(exc)
        raise
    finally:
        (logs / "scorer.json").write_text(
            json.dumps(record, indent=2), encoding="utf-8"
        )
    (logs / "reward.txt").write_text(f"{score}\n", encoding="ascii")


if __name__ == "__main__":
    if sys.argv[1:] == ["--instruction"]:
        _, config = load_task()
        sys.stdout.buffer.write(config.description.encode("utf-8"))
    else:
        grade(LOGS)
