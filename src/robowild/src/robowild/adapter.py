"""Generate individually selected task and robot combinations from the pinned RoboWild index."""

import hashlib
import json
import shutil
import runpy
from pathlib import Path

TASK = "01-01-dexmate"
TEMPLATE = Path(__file__).with_name("task-template")
RECORDINGS = TEMPLATE.parent / "recordings"
NATIVE = json.loads((RECORDINGS / "manifest.json").read_text())
INDEX = json.loads(Path(__file__).with_name("tasks.json").read_text())


SETUPS = {
    f"{task}-{robot.lower().replace('_', '-')}": (task, robot, mode)
    for task, info in INDEX.items()
    for robot, mode in info["robots"].items()
}


def parity_ids():
    """Select two distinct instructions per scene using seeded setup ordering."""
    selected = []
    for scene in sorted({task[:2] for task in INDEX}):
        candidates = [name for name in SETUPS if name.startswith(scene + "-")]
        candidates.sort(
            key=lambda name: hashlib.sha256(f"robowild:0:{name}".encode()).digest()
        )
        tasks = set()
        for name in candidates:
            task = SETUPS[name][0]
            if task not in tasks:
                selected.append(name)
                tasks.add(task)
            if len(tasks) == 2:
                break
        if len(tasks) != 2:
            raise ValueError(f"Scene {scene} needs at least two instructions")
    return selected


class RoboWildAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit=None,
        overwrite=False,
        task_ids=None,
        trajectory=None,
        modal_verifier=False,
    ):
        self.modal_verifier = modal_verifier
        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.trajectory = trajectory

    def run(self):
        selected = sorted(SETUPS) if self.task_ids is None else self.task_ids
        ids = list(dict.fromkeys(f"{x}-dexmate" if x in INDEX else x for x in selected))
        if self.limit is not None and self.limit < 1:
            raise ValueError("--limit must be positive")
        ids = ids[: self.limit]
        if self.trajectory and not self.trajectory.exists():
            raise FileNotFoundError(self.trajectory)
        if self.trajectory and self.trajectory.is_file() and len(ids) > 1:
            raise ValueError("Supply a directory of recordings for multiple tasks")
        validate = runpy.run_path(str(TEMPLATE / "tests/pilot.py"))["validate"]
        jobs = []
        for name in ids:
            if name not in SETUPS:
                raise ValueError(f"Unknown RoboWild setup {name}")
            task, robot, mode = SETUPS[name]
            dest = self.output_dir / name
            if dest.is_symlink():
                raise ValueError("Refusing to overwrite a linked task directory")
            if dest.exists() and not self.overwrite:
                raise FileExistsError(
                    f"{dest} already exists. Use --overwrite to refresh it."
                )
            src = self.trajectory
            if src and src.is_dir():
                src = src / f"{name}.json"
            existing = dest / "solution/trajectory.json"
            if not src and not existing.is_file() and name in NATIVE:
                src = RECORDINGS / f"{name}.json"
                if (
                    hashlib.sha256(src.read_bytes()).hexdigest()
                    != NATIVE[name]["sha256"]
                ):
                    raise ValueError(f"Changed native recording for {name}")
            if src or existing.is_file():
                recording = src or existing
                if not recording.is_file():
                    raise FileNotFoundError(recording)
                data = json.loads(recording.read_text())
                spec = dict(task=task, robot=robot, mode=mode, seed=0, version=1)
                validate(data, spec, INDEX[task]["limit"])
                if set(data) != {"spec", "batches"}:
                    raise ValueError(
                        "Only identity and numeric batches may be packaged"
                    )
            jobs.append((task, robot, name, dest, src))
        for task, robot, name, dest, src in jobs:
            shutil.copytree(
                TEMPLATE,
                dest,
                dirs_exist_ok=self.overwrite,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
            info = INDEX[task]
            setup = dict(task=task, robot=robot, limit=info["limit"])
            (dest / "tests/setup.json").write_text(json.dumps(setup) + "\n")
            (dest / "instruction.md").write_text(info["instruction"] + "\n")
            if src:
                shutil.copyfile(src, dest / "solution/trajectory.json")
            available = (dest / "solution/trajectory.json").is_file()
            config = dest / "task.toml"
            config.write_text(
                config.read_text()
                .replace("01-01-dexmate", name)
                .replace(
                    "oracle_trajectory_available = false",
                    f"oracle_trajectory_available = {str(available).lower()}",
                )
                .replace('task_id = "01-01"', f'task_id = "{task}"')
                .replace('robot = "Dexmate"', f'robot = "{robot}"')
                .replace(
                    "robot_api_call_limit = 100",
                    f"robot_api_call_limit = {info['limit']}",
                )
            )
            if self.modal_verifier:
                # Harbor still transfers artifacts into a separate clean container.
                # The custom verifier runs the trusted simulation remotely.
                config.write_text(
                    config.read_text().split("[verifier.environment]")[0]
                    + "[verifier.environment]\ncpus = 1\nmemory_mb = 1024\n"
                )
                shutil.copyfile(
                    TEMPLATE / "environment/Dockerfile", dest / "tests/Dockerfile"
                )
            print(dest)
