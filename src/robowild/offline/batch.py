"""Run compatible public-action replays together on a trusted GPU host."""

import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys


def route(task_text, index):
    # The pinned command workspace writes an exact instruction between these markers.
    title, separator, _ = task_text.partition("\n\nAttempts: ")
    if not separator or not title.startswith("# Task\n\n"):
        raise ValueError("Unrecognized RoboWild task header")
    instruction = title.removeprefix("# Task\n\n").strip()
    return index[instruction]


def prepare(candidates, index, pilot, root):
    validate = runpy.run_path(str(pilot))["validate"]
    instructions = {}
    tasks = []
    robots = set()
    for name, payload in candidates.items():
        data = json.loads(payload)
        task = data["spec"]["task"]
        robot = data["spec"]["robot"]
        entry = index[task]
        spec = dict(
            task=task, robot=robot, mode=entry["robots"][robot], seed=0, version=1
        )
        batch = validate(data, spec, entry["limit"])
        text = entry["instruction"].strip()
        if text in instructions or name != task:
            raise ValueError("Expected one candidate per unique task instruction")
        instructions[text] = task
        robots.add(robot)
        tasks.append(
            (
                task,
                dict(spec=spec, batches=batch),
                dict(task=task, robot=robot, limit=entry["limit"]),
            )
        )
    if len(robots) != 1:
        raise ValueError("Run one robot per batch")
    root.mkdir(parents=True, exist_ok=False)
    for task, recording, setup in tasks:
        folder = root / task
        folder.mkdir()
        (folder / "trajectory.json").write_text(json.dumps(recording, allow_nan=False))
        (folder / "setup.json").write_text(json.dumps(setup))
        shutil.copyfile(pilot, folder / "pilot.py")
    (root / "routes.json").write_text(json.dumps(instructions))
    command = [sys.executable, str(Path(__file__).resolve()), "worker", str(root)]
    (root / "agent.json").write_text(
        json.dumps(dict(backend="command", command=command))
    )
    return robots.pop()


def execute(candidates, index, pilot, root, gpus, lanes):
    if gpus < 1 or lanes < 1:
        raise ValueError("Expected positive GPU and lane counts")
    root = root.resolve()
    runtime = runpy.run_path(str(pilot))
    runtime["check_license"]()
    revision = runtime["asset_revision"](Path(os.environ["ASSETS_DIR"]))
    robot = prepare(candidates, index, pilot, root)
    (root / "asset-revision").write_text(revision)
    checkout = Path(os.environ["ROBOWILD_CHECKOUT"]).resolve()
    options = dict(
        robot_type=robot,
        control_mode=index[next(iter(candidates))]["robots"][robot],
        assets_dir=os.environ["ASSETS_DIR"],
        curobo_source=os.environ["CUROBO_SOURCE"],
    )
    # The command backend would otherwise omit the call limit. Group by budget.
    limits = {index[task]["limit"] for task in candidates}
    if len(limits) != 1:
        raise ValueError("Run different task budgets separately")
    options["call_limit"] = limits.pop()
    output = root / "evaluation"
    subprocess.run(
        [
            "robowild-harness",
            "eval",
            "--environment",
            "robowild",
            "--environment-checkout",
            str(checkout),
            "--tasks",
            ",".join(sorted(candidates)),
            "--assignment-options",
            json.dumps(options),
            "--agent",
            str(root / "agent.json"),
            "--worker-python",
            os.environ.get("WORKER_PYTHON", sys.executable),
            "--tool-profile",
            "full",
            "--mode",
            "shared_vector",
            "--seed",
            "0",
            "--rounds",
            "1",
            "--gpus",
            str(gpus),
            "--envs-per-gpu",
            str(lanes),
            "--output",
            str(output),
            "--agent-timeout",
            "3300",
        ],
        cwd=checkout,
        check=True,
    )
    report = json.loads((output / "report.json").read_text())
    batch = json.loads((output / "batch.json").read_text())
    scores = {}
    if report["ledger_status"] != "completed" or set(
        report["task_success_rates"]
    ) != set(candidates):
        raise ValueError("Incomplete ledger")
    for job in batch["jobs"].values():
        task = job["task_id"]
        folder = root / task
        if (
            job["status"] != "completed"
            or not (folder / "finished").exists()
            or task in scores
        ):
            raise ValueError(f"Missing or duplicate completion for {task}")
        outcome = job["result"]["trusted_outcome"]
        steps = sum(
            map(len, json.loads((folder / "trajectory.json").read_text())["batches"])
        )
        row = report["task_success_rates"][task]
        if not (
            outcome["steps_used"] == steps
            and row["jobs"] == row["evaluated"] == 1
            and row["successful"]
            == outcome["success"]
            == outcome["metrics"]["native_evaluation"]["success"]
        ):
            raise ValueError(f"Conflicting evidence for {task}")
        scores[task] = row["successful"]
    if scores.keys() != candidates.keys():
        raise ValueError("Missing results")
    (root / "scores.json").write_text(json.dumps(scores, indent=2))
    return scores


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        root = Path(sys.argv[2])
        task = route(
            Path("TASK.md").read_text(), json.loads((root / "routes.json").read_text())
        )
        folder = root / task
        os.execv(
            sys.executable,
            [sys.executable, str(folder / "pilot.py"), "worker", str(folder), "replay"],
        )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--gpus", type=int, default=1)
    parser.add_argument("--lanes", type=int, default=2)
    src = Path(__file__).resolve().parents[1] / "src/robowild"
    parser.add_argument("--index", type=Path, default=src / "tasks.json")
    parser.add_argument(
        "--pilot", type=Path, default=src / "task-template/tests/pilot.py"
    )
    args = parser.parse_args()
    files = {
        json.loads(p.read_text())["spec"]["task"]: p.read_bytes() for p in args.files
    }
    if len(files) != len(args.files):
        raise ValueError("Duplicate task ID")
    print(
        execute(
            files,
            json.loads(args.index.read_text()),
            args.pilot.resolve(),
            args.out,
            args.gpus,
            args.lanes,
        )
    )
