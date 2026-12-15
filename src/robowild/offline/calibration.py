"""Collect offline Dexmate poses on a trusted development GPU, never in a task."""

import argparse
import json
from pathlib import Path


def snapshot(env, names):
    from robowild.bench.env.isaaclab_env import _as_torch

    def lane(tensor):
        return _as_torch(tensor).detach().cpu().numpy()[0].tolist()

    def bodies(data):
        return {
            name: pos + quat
            for name, pos, quat in zip(
                data.body_names,
                lane(data.body_pos_w),
                lane(data.body_quat_w),
                strict=True,
            )
        }

    scene = env.scene
    robot = scene["robot"].data
    joints = dict(zip(robot.joint_names, lane(robot.joint_pos), strict=True))
    state = {
        "robot": {
            k: v
            for k, v in bodies(robot).items()
            if k in ("base", "L_gripper_base", "R_gripper_base", "arm_center")
        },
        "objects": {},
        "joints": {},
    }
    # Match the stationary, initially open-handed Dexmate development resets.
    state["hold"] = [
        *[joints[f"L_arm_j{i}"] for i in range(1, 8)],
        0,
        *[joints[f"R_arm_j{i}"] for i in range(1, 8)],
        0,
        *[joints[f"torso_j{i}"] for i in range(1, 4)],
        0,
        0,
        0,
        0,
        0,
        0,
    ]
    for name in names:
        data = scene[name].data
        if name in scene.articulations:
            state["objects"][name] = bodies(data)
            state["joints"][name] = dict(
                zip(data.joint_names, lane(data.joint_pos), strict=True)
            )
        else:
            state["objects"][name] = {
                "root": lane(data.root_pos_w) + lane(data.root_quat_w)
            }
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task")
    parser.add_argument("output", type=Path)
    parser.add_argument("entities", nargs="+")
    parser.add_argument("--isaaclab-root", required=True)
    parser.add_argument("--trajectory", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    from robowild.bench.env.isaaclab_env import IsaacLabEnvWrapper
    import numpy as np

    wrapper = IsaacLabEnvWrapper(
        isaaclab_root=args.isaaclab_root,
        robot_type="Dexmate",
        control_mode="joint_position",
        headless=True,
        enable_cameras=True,
        max_steps=None,
        recording_per_lane=True,
    )
    wrapper.configure_suite("robowild", task_ids=[args.task])
    wrapper.reset(0, seed=0)
    env = wrapper.env.unwrapped
    result = {"task": args.task, "initial": snapshot(env, args.entities)}
    if args.trajectory:
        data = json.loads(args.trajectory.read_text())
        if data["spec"] != dict(
            task=args.task, robot="Dexmate", mode="joint_position", seed=0, version=1
        ):
            raise ValueError("Mismatched trajectory")
        states = []
        for batch in data["batches"]:
            for row in batch:
                command = np.asarray(row, dtype=np.float32)
                if command.shape != (25,) or not np.isfinite(command).all():
                    raise ValueError("Expected 25 finite Dexmate action values")
                wrapper.step_native(command)
                states.append(snapshot(env, args.entities))
        result.update(states=states, diagnostic_evaluation=wrapper.evaluate())
    with args.output.open("x") as stream:
        json.dump(result, stream, allow_nan=False, indent=2)


if __name__ == "__main__":
    main()
