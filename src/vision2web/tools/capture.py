"""Deploy a generated task's candidate and capture initial nodes without scoring.

This uses the generated separate-verifier context. It writes capture.json, never
reward.txt, and does not run a coding model, GUI judge, or visual judge.
"""

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

from PIL import Image


def check_capture(task, out):
    """Match the receipt and PNGs to the task's initial checkpoints, including empty ones."""
    task_id = json.loads((task / "tests/task.json").read_text())["id"]
    workflows = json.loads((task / "tests/data" / task_id / "workflow.json").read_text())
    expected = []
    for index, workflow in enumerate(workflows):
        names = [
            name
            for name, node in workflow.get("prototype", {}).items()
            if not workflow.get("content") or node.get("idx", 0) == 0
        ]
        if names:
            expected.append({"workflow": index, "names": names, "exit_code": 0})
    receipt = json.loads((out / "capture.json").read_text())
    if receipt != {
        "mode": "capture-only",
        "task": task_id,
        "deployed": True,
        "captures": expected,
        "benchmark_reward": None,
        "model_calls": 0,
    } or any((out / f).exists() for f in ("reward.txt", "reward.json", "failure.json")):
        raise ValueError("Expected a successful ungraded capture of this task")
    images = out / "evaluation/test_results/prototypes"
    names = {f"{name}_actual.png" for step in expected for name in step["names"]}
    if {p.name for p in images.glob("*_actual.png")} != names:
        raise ValueError("Captured images differ from the initial checkpoints")
    for name in names:
        with Image.open(images / name, formats=["PNG"]) as image:
            image.verify()
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--network", choices=("none", "bridge"), default="bridge")
    parser.add_argument("--cpus", type=int, default=2)
    parser.add_argument("--memory-mb", type=int, default=2048)
    args = parser.parse_args()
    if args.cpus <= 0 or args.memory_mb <= 0:
        parser.error("CPU and memory limits must be positive")
    task = args.task.resolve()
    if not (task / "solution/reference/start.sh").is_file():
        parser.error("Generate this task with an explicit --reference-dir first")
    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        parser.error("Choose a new or empty capture directory")
    name = "v2w-draft-" + task.name
    image = name + ":capture"
    env = dict(os.environ)
    helper = Path("/Applications/Docker.app/Contents/Resources/bin")
    if helper.is_dir():
        env["PATH"] = str(helper) + os.pathsep + env["PATH"]

    def command(argv, check=True, timeout=1800):
        p = subprocess.run(
            argv, check=False, env=env, capture_output=True, text=True, timeout=timeout
        )
        with (out / "commands.log").open("a") as f:
            f.write(
                json.dumps(
                    {"args": argv, "code": p.returncode, "stdout": p.stdout, "stderr": p.stderr}
                )
                + "\n"
            )
        if check and p.returncode:
            raise RuntimeError(p.stderr[-1500:] + p.stdout[-1500:])
        return p

    command(["docker", "build", "-t", image, str(task / "tests")])
    cid = command(
        [
            "docker",
            "run",
            "-d",
            "--name",
            name,
            "--network",
            args.network,
            "--cpus",
            str(args.cpus),
            "--memory",
            f"{args.memory_mb}m",
            "--memory-swap",
            f"{args.memory_mb}m",
            "--pids-limit",
            "384",
            "--shm-size",
            "256m",
            image,
            "sleep",
            "infinity",
        ]
    ).stdout.strip()
    try:
        command(["docker", "cp", str(task / "environment/input") + "/.", cid + ":/workspace"])
        command(["docker", "cp", str(task / "solution/reference") + "/.", cid + ":/workspace"])
        started = time.monotonic()
        run = command(
            ["docker", "exec", cid, "python", "/tests/verify.py", "--capture-only"], check=False
        )
        command(["docker", "cp", cid + ":/logs/verifier/.", str(out)])
        if run.returncode:
            raise RuntimeError("Capture-only failed; inspect the saved deploy and command logs")
        result = check_capture(task, out)
        result["wall_seconds"] = round(time.monotonic() - started, 2)
        result["container_image"] = image
        result["network"] = args.network
        result["cpus"] = args.cpus
        result["memory_mb"] = args.memory_mb
        (out / "capture.json").write_text(json.dumps(result, indent=2) + "\n")
        print((out / "capture.json").read_text())
    finally:
        command(["docker", "rm", "-f", cid], check=False)


if __name__ == "__main__":
    main()
