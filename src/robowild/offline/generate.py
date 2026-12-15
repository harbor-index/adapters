"""Rebuild calibrated Dexmate candidates locally before booking any simulator time."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PLANNERS = {"01-01": "plan.py", "27-02": "page_turn.py", "27-05": "lamp.py"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urdf", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--tasks", choices=PLANNERS, nargs="+", default=list(PLANNERS))
    args = parser.parse_args()
    if args.workers < 1 or len(set(args.tasks)) != len(args.tasks):
        parser.error("Choose unique tasks and at least one worker")
    src = HERE.parent / "src/robowild"
    index = json.loads((src / "tasks.json").read_text())
    validate = runpy.run_path(str(src / "task-template/tests/pilot.py"))["validate"]
    args.output.mkdir(parents=True, exist_ok=False)

    def build(task):
        output = args.output / f"{task}-dexmate.json"
        subprocess.run(
            [sys.executable, HERE / PLANNERS[task], args.urdf, output],
            check=True,
            env=dict(
                os.environ,
                OMP_NUM_THREADS="1",
                OPENBLAS_NUM_THREADS="1",
                VECLIB_MAXIMUM_THREADS="1",
            ),
        )
        data = json.loads(output.read_text())
        validate(
            data,
            dict(task=task, robot="Dexmate", mode="joint_position", version=1, seed=0),
            index[task]["limit"],
        )
        return task, sum(map(len, data["batches"]))

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for task, steps in pool.map(build, args.tasks):
            print(f"{task}   {steps} actions   candidate only")


if __name__ == "__main__":
    main()
