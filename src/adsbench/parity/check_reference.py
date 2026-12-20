"""Compare pinned upstream and generated grading with no agent or model calls."""

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import verifiers.v1 as vf
from verifiers.v1.trace import TraceTask
from verifiers.v1.utils.loaders import taskset_class

from adsbench import AdsBenchConfig, grader, taskset


class Workspace:
    """Run only the file collection hook in a temporary local working directory."""

    def __init__(self, directory: Path):
        self.directory = directory

    async def run(self, argv, env):
        process = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, *argv[1:]],
            cwd=self.directory,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return vf.ProgramResult(
            exit_code=process.returncode,
            stdout=process.stdout,
            stderr=process.stderr,
        )


async def check(dataset: Path, root: Path) -> None:
    for module, digest in (
        (taskset, "4d9fcd56ba5b4e14ab7e61c95698852697831fad75cbdb2fbc6f751e9b175f43"),
        (grader, "69e6effe6528bafe0c530d2975fe86616f7ac1d9bf51ad1776f54131a3a94648"),
    ):
        if hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected upstream source: {module.__file__}")
    config = tomllib.loads(Path(__file__).with_name("workspace-files.toml").read_text())
    cfg = AdsBenchConfig(**config["env"]["taskset"])
    tasks = taskset_class(cfg.id)(cfg).load()
    if config["num_rollouts"] != 1 or [t.data.id for t in tasks] != [
        f"T{i:02}" for i in range(1, 26)
    ]:
        raise ValueError("Expected one attempt on each of T01 through T25")

    workspace = Workspace(root)
    submission = root / "answer.json"
    reward = root / "reward.txt"
    cases = 0
    for task in tasks:
        path = dataset / f"adsbench-{task.data.id.lower()}"
        if (path / "instruction.md").read_bytes() != task.data.prompt.encode():
            raise ValueError(f"Different prompt for {path.name}")
        inputs = {
            p.name: p.read_bytes() for p in (path / "environment/inputs").iterdir()
        }
        if inputs != {k: v.encode() for k, v in task.data.input_files.items()}:
            raise ValueError(f"Different input files for {path.name}")
        if (path / "tests/grader.py").read_bytes() != Path(
            grader.__file__
        ).read_bytes():
            raise ValueError(f"Different grader for {path.name}")

        gold = (path / "solution/answer.json").read_bytes()
        # Deliberately disagree with the final message in both directions.
        controls = [
            ("valid file", gold, "{}", 1),
            ("wrong file", b"{}", gold.decode(), 0),
            ("missing", None, gold.decode(), 0),
            ("extra prose", b"Answer: " + gold, gold.decode(), 0),
            ("duplicate key", gold.rstrip()[:-1] + b"," + gold[1:], gold.decode(), 0),
        ]
        if task is tasks[0]:
            controls.extend(
                [
                    ("invalid UTF-8", b"\xff", "", 0),
                    ("symlink", None, "", 0),
                    ("pipe", None, "", 0),
                    ("empty", b"", gold.decode(), 0),
                    ("at limit", gold.ljust(65536), "", 1),
                    ("over limit", gold.ljust(65537), "", 0),
                    (
                        "nested",
                        b'{"x":' + b"[" * 1000 + b"0" + b"]" * 1000 + b"}",
                        "",
                        0,
                    ),
                ]
            )
        for label, data, message, expected in controls:
            submission.unlink(missing_ok=True)
            reward.unlink(missing_ok=True)
            breakdown = root / "breakdown.json"
            breakdown.unlink(missing_ok=True)
            if label == "symlink":
                submission.symlink_to(path / "solution/answer.json")
            elif label == "pipe":
                os.mkfifo(submission)
            elif data is not None:
                submission.write_bytes(data)
            trace = vf.Trace(
                task=TraceTask(type=type(task).__name__, data=task.data),
                agent=vf.AgentInfo(config=vf.AgentConfig()),
                root_reply=message,
            )
            await task.finalize(trace, workspace)
            await task.score(trace)
            result = await asyncio.to_thread(
                subprocess.run,
                [
                    sys.executable,
                    "-B",
                    "-I",
                    "-S",
                    path / "tests/verify.py",
                    submission,
                    reward,
                ],
                cwd=root,
                check=False,
                timeout=10,
            )
            if (
                trace.root_reply != message
                or trace.reward != expected
                or trace.metrics["passed_strict"] != expected
                or result.returncode != 1 - expected
                or reward.read_text() != f"{expected}\n"
            ):
                raise ValueError(f"Unexpected verdict on {path.name}: {label}")
            metrics = (
                "passed_recoverable",
                "strict_json_clean",
                "fields_passed",
                "fields_total",
            )
            expected_scores = {
                "reward": expected,
                **{k: trace.metrics[k] for k in metrics},
            }
            if json.loads(breakdown.read_text()) != expected_scores:
                raise ValueError(f"Different diagnostics on {path.name}: {label}")
            cases += 1
    print(
        f"Matched {len(tasks)} prompts, input sets and graders. Verdicts and diagnostics matched on {cases} file checks."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(check(parser.parse_args().dataset.resolve(), Path(directory)))
