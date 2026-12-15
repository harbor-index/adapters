"""Audit complete Harbor oracle jobs and run lint against the same task files."""

import argparse
import hashlib
import json
import subprocess
import sys
import warnings
from collections import Counter
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from robowild.adapter import SETUPS, INDEX  # noqa: E402


def verified(result, checksum):
    rewards = (result.get("verifier_result") or {}).get("rewards")
    return bool(
        result.get("finished_at")
        and result.get("exception_info") is None
        and result["agent_info"]["name"] == "oracle"
        and result["task_checksum"] == checksum
        and rewards == {"reward": 1}
        and type(rewards["reward"]) in (int, float)
    )


def collect(jobs, checksums):
    passed = set()
    seen = set()
    for job in jobs:
        summary = json.loads((job / "result.json").read_text())
        trials = sorted(job.glob("*/result.json"))
        if (
            not summary.get("finished_at")
            or len(trials) != summary["n_total_trials"]
            or not trials
        ):
            raise ValueError(f"Incomplete Harbor job {job}")
        for path in trials:
            result = json.loads(path.read_text())
            name = result["task_name"].removeprefix("robowild/")
            if name in seen or name not in checksums:
                raise ValueError(f"Unexpected or repeated trial {path}")
            seen.add(name)
            if verified(result, checksums[name]):
                passed.add(name)
            else:
                print(f"Check trial {path}", file=sys.stderr)
    return passed


def main():
    from harbor.models.task.task import Task

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("jobs", nargs="*", type=Path)
    parser.add_argument("--native", nargs="+", type=Path, default=[])
    args = parser.parse_args()
    if len(SETUPS) != 341:
        parser.error("Expected the pinned 341-setup inventory")
    dirs = {d.name: d for d in args.dataset.iterdir() if d.is_dir()}
    if dirs.keys() - SETUPS.keys() or not dirs:
        parser.error("Empty dataset or unknown task directories")
    recorded = set()
    checksums = {}
    for name, directory in sorted(dirs.items()):
        task = Task(directory)
        if task.name != f"robowild/{name}":
            parser.error(f"Wrong task identity in {name}")
        if (directory / "solution/trajectory.json").is_file():
            recorded.add(name)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            checksums[name] = task.checksum
    from coverage_report import audit

    index = {
        (task, robot): dict(mode=mode, limit=INDEX[task]["limit"])
        for task, robot, mode in SETUPS.values()
    }
    names = {(task, robot): name for name, (task, robot, _) in SETUPS.items()}
    native = set()
    seen = set()
    for run in args.native:
        key, info = audit(run, index)
        name = names[key]
        if name in seen or name not in recorded:
            parser.error(f"Unexpected or repeated native result for {name}")
        seen.add(name)
        recording = dirs[name] / "solution/trajectory.json"
        if hashlib.sha256(recording.read_bytes()).hexdigest() != info["sha256"]:
            parser.error(f"Stale native replay for {name}")
        if info["status"] == "verified":
            native.add(name)
    passed = collect(args.jobs, checksums)
    if passed - recorded:
        parser.error("Harbor pass reported for a setup without a trajectory")
    lint = subprocess.run(
        [
            str(Path(sys.executable).with_name("harbor")),
            "lint",
            *sorted(dirs.values()),
            "--select",
            "ALL",
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    clean = lint.returncode == 0 and json.loads(lint.stdout) == []
    if not clean:
        print(lint.stdout, lint.stderr, file=sys.stderr)
    print(f"RoboWild   |   Harbor {version('harbor')}   |   Oracle verification\n")
    print(
        f"{'Robot':18} {'Expected':>9} {'Generated':>10} {'Native':>9} {'Reward 1.0':>12}"
    )
    counts = [
        Counter(SETUPS[k][1] for k in keys) for keys in (SETUPS, dirs, native, passed)
    ]
    for robot in sorted(counts[0]):
        print(
            f"{robot:18} {counts[0][robot]:9} {counts[1][robot]:10} {counts[2][robot]:9} {counts[3][robot]:12}"
        )
    print(
        f"{'Total':18} {len(SETUPS):9} {len(dirs):10} {len(native):9} {len(passed):12}\n"
    )
    print(
        f"harbor lint --select ALL   {len(dirs)}/{len(SETUPS)} checked   "
        + ("0 findings" if clean else "FAILED")
    )
    print(f"Packaged oracle trajectories   {len(recorded)}/{len(dirs)} generated tasks")
    ok = clean and passed == SETUPS.keys() and (not args.native or native == passed)
    if not args.native:
        print("No native replays supplied")
    if not args.jobs:
        print("No Harbor jobs supplied")
    print(
        f"{'PASS' if ok else 'INCOMPLETE'}   {len(passed)}/{len(SETUPS)} Harbor oracle passes"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
