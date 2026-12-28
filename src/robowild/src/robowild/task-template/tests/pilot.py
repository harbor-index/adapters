"""Single-host trusted manual session and data-only RoboWild replay."""

import argparse
import json
import math
import os
import re
from pathlib import Path
import subprocess
import sys
import time

DEFAULT_SPEC = dict(task="01-01", robot="Dexmate", mode="joint_position", seed=0, version=1)
DEFAULT_LIMIT = 100
ROBOT_LAYOUTS = {
    "Dexmate": ("joint_position", 25),
    "Aloha": ("joint_position", 17),
    "franka_mobile": ("joint_position", 12),
    # Default harness hand_control is synergy+fingers: 99 body keyframe values
    # plus a closure and seven offsets for each Dex3 hand.
    "G1Dex3": ("bfm", 115),
}
SETUP_PATH = Path(__file__).with_name("setup.json")


def load_setup(path=SETUP_PATH):
    """Load task identity and API budget from the trusted adjacent setup file."""
    if not path.is_file():
        return DEFAULT_SPEC.copy(), DEFAULT_LIMIT
    setup = json.loads(path.read_text())
    if not isinstance(setup, dict):
        raise ValueError("Expected setup.json to contain an object")
    task = setup.get("task")
    robot_type = setup.get("robot")
    limit = setup.get("limit")
    if not isinstance(task, str) or not re.fullmatch(r"\d{2}-\d{2}", task):
        raise ValueError("setup.json task must be a RoboWild task ID such as 27-05")
    if robot_type not in ROBOT_LAYOUTS:
        raise ValueError(f"Unsupported RoboWild robot type {robot_type!r}")
    if type(limit) is not int or limit < 1:
        raise ValueError("setup.json limit must be a positive integer")
    mode, _ = ROBOT_LAYOUTS[robot_type]
    return ({**DEFAULT_SPEC, "task": task, "robot": robot_type, "mode": mode}, limit)


SPEC, LIMIT = load_setup()


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False, indent=2))
    tmp.replace(path)


def validate(data, spec=SPEC, limit=LIMIT, *, live=False):
    if not isinstance(data, dict) or data.get("spec") != spec:
        raise ValueError("Wrong trajectory identity or seed")
    batches = data.get("batches")
    if live and batches == []:
        return []
    if not isinstance(batches, list) or not 1 <= len(batches) <= limit:
        raise ValueError(f"Expected 1–{limit} step batches")
    robot_type = spec.get("robot")
    if robot_type not in ROBOT_LAYOUTS:
        raise ValueError(f"Unsupported RoboWild robot type {robot_type!r}")
    mode, width = ROBOT_LAYOUTS[robot_type]
    if spec.get("mode") != mode:
        raise ValueError(f"{robot_type} trajectories require {mode} control mode")
    for batch in batches:
        if not isinstance(batch, list) or not batch:
            raise ValueError("Missing actions")
        for row in batch:
            if not isinstance(row, list) or len(row) != width:
                raise ValueError(f"Expected {width} columns for {robot_type} {mode}")
            if not all(type(x) in (int, float) and math.isfinite(x) for x in row):
                raise ValueError("Expected finite numeric actions")
    return batches


def execute(robot, batch):
    result = robot.step(actions=batch)
    if result["execution_status"] != "completed" or result["executed_steps"] != len(
        batch
    ):
        raise RuntimeError(
            f"Incomplete motion. Executed {result['executed_steps']}/{len(batch)} "
            f"actions ({result['execution_status']}). Discard this attempt and reset."
        )
    return result


def live_call(robot, command, data, root):
    tool = command["tool"]
    if tool in (
        "get_scene_state", "get_robot_state", "plan_motion", "solve_ik",
        "get_camera_point_3d", "sensors_to_collision_world",
    ):
        return getattr(robot, tool)(**command.get("args", {}))
    if tool != "step":
        raise ValueError("Unsupported recording command")
    batch = command["actions"]
    validate({"spec": SPEC, "batches": [batch]})
    result = robot.step(actions=batch)
    count = result["executed_steps"]
    status = result["execution_status"]
    if (type(count) is not int or not 0 <= count <= len(batch)
            or status not in {"completed", "safety_stop", "fallen", "task_time_limit",
                              "simulation_horizon", "deadline"}
            or (status == "completed" and count != len(batch))):
        raise RuntimeError("Inconsistent motion feedback")
    if count:
        data["batches"].append(batch[:count])
        save(root / "trajectory.json", data)
    return result


def record(robot, root, robot_error=()):
    # Only recording mode consumes public robot requests. Replay never reads these.
    data = {"spec": SPEC, "batches": []}
    (root / "workspace.txt").write_text(str(Path.cwd()))
    # The pinned harness publishes this before starting the command runner.
    # Querying get_scene_state here would spend one of the agent's native calls.
    initial = json.loads((Path.cwd() / "latest_observation.json").read_text())
    save(root / "scene.json", initial)
    request = root / "next.json"
    while True:
        while not request.exists():
            time.sleep(0.2)
        command = json.loads(request.read_text())
        request.unlink()
        tool = command["tool"]
        if tool in ("done", "agent_exit"):
            validate(data, live=True)
            save(root / "trajectory.json", data)
            return tool
        try:
            result = live_call(robot, command, data, root)
        except robot_error as exc:
            if exc.code != "invalid_argument" or exc.execution_started is not False:
                raise
            result = {"rejection": {"message": str(exc), "details": exc.details, "code": exc.code}}
        save(root / "response.json", result)


def worker(robot, root, mode, robot_error=()):
    if mode == "smoke":
        from PIL import Image

        scene = robot.get_scene_state()
        for phase in ("before", "after"):
            if phase == "after":
                scene = execute(robot, [scene["hold_action"]])["scene_state"]
            if not scene["images"]:
                raise RuntimeError("No RGB frames")
            for index, frame in enumerate(scene["images"]):
                with Image.open(frame["path"]) as im:
                    im = im.convert("RGB")
                    if im.size != (frame["width"], frame["height"]) or not any(
                        hi > lo for lo, hi in im.getextrema()
                    ):
                        raise RuntimeError(f"Invalid camera frame: {frame['name']}")
                    im.save(root / f"{phase}-{index}.png")
                    print(phase, frame["name"], im.size, flush=True)
    elif mode == "record":
        if record(robot, root, robot_error) == "agent_exit":
            # Leave done() to the harness's trusted finalization path.
            (root / "agent_exit").touch()
            (root / "finished").touch()
            return
    else:
        for batch in validate(json.loads((root / "trajectory.json").read_text())):
            execute(robot, batch)
    # The command backend may close its connection as it processes done().
    # Record only that all motion was acknowledged. The caller separately
    # requires a completed, evaluated job in the native report.
    (root / "finished").touch()
    robot.done()


def missing_done(row):
    result = row["result"]
    outcome = result["trusted_outcome"]
    return (row["status"] == "failed"
            and result["agent"]["error"] == "missing_done"
            and outcome["termination_reason"] == "missing_done"
            and outcome["success"] is False
            and outcome.get("evaluation_available", True))


def score(report, task_id=SPEC["task"], *, missing=False):
    counts = report["job_counts"]
    rates = report["task_success_rates"]
    if (
        report["environment"] != "robowild"
        or report["ledger_status"] != "completed"
        or counts["total"] != 1
        or counts["by_status"].get("failed" if missing else "completed") != 1
        or counts["evaluated"] != 1
        or set(rates) != {task_id}
    ):
        raise ValueError(f"No completed, evaluated {task_id} trial")
    row = rates[task_id]
    result = row["successful"]
    if (
        row["jobs"] != 1
        or row["evaluated"] != 1
        or type(result) is not int
        or result not in (0, 1)
        or (missing and result != 0)
        or counts["successful"] != result
    ):
        raise ValueError("Inconsistent RoboWild report")
    return result


def asset_revision(assets):
    pin = Path(__file__).with_name("asset-revision").read_text().strip()
    if (assets / ".git").exists():
        actual = subprocess.check_output(
            ["git", "-C", str(assets), "rev-parse", "HEAD"], text=True
        ).strip()
    else:
        # Modal mounts only the LFS payload and its verified checkout marker.
        actual = (assets.parent / "revision").read_text().strip()
    if not re.fullmatch("[a-f0-9]{40}", pin) or actual != pin:
        raise ValueError("Unexpected RoboWild asset revision")
    return actual


def check_license():
    if os.environ.get("OMNI_KIT_ACCEPT_EULA") != "YES":
        raise RuntimeError("Explicit NVIDIA license acceptance required before simulation")


def launch(mode, root, trajectory):
    check_license()
    checkout = Path(os.environ["ROBOWILD_CHECKOUT"]).resolve()
    assets = Path(os.environ["ASSETS_DIR"]).resolve()
    curobo = Path(os.environ["CUROBO_SOURCE"]).resolve()
    for path in (
        checkout / "robowild-harness",
        assets / f"scenes/scene{SPEC['task'][:2]}/scene_split.yaml",
        curobo,
    ):
        if not path.exists():
            raise FileNotFoundError(path)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    (root / "asset-revision").write_text(asset_revision(assets))
    if mode == "replay":
        data = json.loads(trajectory.read_text())
        save(root / "trajectory.json", {"spec": SPEC, "batches": validate(data)})
    command = [sys.executable, str(Path(__file__).resolve()), "worker", str(root), mode]
    save(root / "agent.json", {"backend": "command", "command": command})
    opts = dict(
        robot_type=SPEC["robot"],
        control_mode=SPEC["mode"],
        assets_dir=str(assets),
        curobo_source=str(curobo),
        call_limit=LIMIT,
    )
    output = root / "evaluation"
    process = subprocess.run(
        [
            "robowild-harness",
            "eval",
            "--environment",
            "robowild",
            "--environment-checkout",
            str(checkout),
            "--tasks",
            SPEC["task"],
            "--assignment-options",
            json.dumps(opts),
            "--agent",
            str(root / "agent.json"),
            "--worker-python",
            os.environ.get("WORKER_PYTHON", sys.executable),
            "--tool-profile",
            "full",
            "--seed",
            str(SPEC["seed"]),
            "--rounds",
            "1",
            "--gpus",
            "1",
            "--envs-per-gpu",
            "1",
            "--output",
            str(output),
            "--agent-timeout",
            "3300",
        ],
        cwd=checkout,
        check=False,
    )
    missing = False
    if mode == "record" and (root / "agent_exit").exists():
        [row] = json.loads((output / "batch.json").read_text())["jobs"].values()
        missing = missing_done(row)
    if not missing or process.returncode != 1:
        process.check_returncode()
    if not (root / "finished").is_file():
        raise RuntimeError("Robot motion did not finish")
    result = score(json.loads((output / "report.json").read_text()), SPEC["task"], missing=missing)
    (root / "score.txt").write_text(f"{result}\n")
    print(f"RoboWild {SPEC['task']} ({SPEC['robot']}) reward = {result}")


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        sys.stdin.read()  # Command backend delivers the prompt on stdin.
        sys.path.insert(0, str(Path.cwd()))
        from robot import robot

        from robot_sdk import RobotError

        worker(robot, Path(sys.argv[2]), sys.argv[3], RobotError)
    else:
        parser = argparse.ArgumentParser()
        parser.add_argument("mode", choices=["record", "replay", "smoke"])
        parser.add_argument("directory", type=Path)
        parser.add_argument("--trajectory", type=Path)
        args = parser.parse_args()
        if (args.mode == "replay") != bool(args.trajectory):
            parser.error("Only replay requires --trajectory")
        launch(args.mode, args.directory.resolve(), args.trajectory)
