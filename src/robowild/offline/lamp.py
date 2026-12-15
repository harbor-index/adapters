"""Desk lamp brightness control for Dexmate at seed zero, task 27-05."""

import argparse
import json
from pathlib import Path
import numpy as np
from plan import Arm, Plan, frame, pose, rot, rv


def generate(snapshot, urdf):
    base = np.linalg.inv(pose(snapshot["robot"]["base"]))
    knob = base @ pose(snapshot["objects"]["model_desk_lamp_006"]["E_knob_2"])
    arm = Arm(urdf, side="L")
    hold = np.array(snapshot["hold"])
    p = Plan(arm, hold)
    # Approach from the front to avoid the bar above the knob. Keep the other
    # hand between the desktop and shelf throughout the torso motion.
    orient = rot([0, -0.52, 0]) @ np.diag([1, -1, -1]) @ rot([0, 0, np.pi / 2])
    hover = frame(knob[:3, 3] + [0.0065, 0, 0.049], orient)
    q0 = p.q
    goal = arm.solve(hover, q0)
    tuck = np.array([-1.8, -0.45, 0.2, -2.7, 0.32, -1.1, 0.2])
    for t in np.linspace(0.1, 1, 10):
        p.append(q0 * (1 - t) + goal * t, min(1.0, 1.3 * t))
        p.rows[-1][8:15] = (1 - t) * hold[8:15] + t * tuck
        p.rows[-1][15] = 0.85 * t
    p.pause(2)
    # The pad makes contact off-centre. Two tangential strokes increase
    # the joint angle before the hand lifts clear.
    for delta, n, pause in [
        ([0, 0, -37], 4, 2),
        ([5, -4, -7.8], 3, 1),
        ([0, 10, -1], 5, 1),
        ([-9, 2, 0], 5, 1),
        ([-12, 0, 31], 3, 1),
    ]:
        start = arm.fk(p.q)
        target = start.copy()
        target[:3, 3] += np.array(delta) * 0.001
        for t in np.linspace(0, 1, n + 1)[1:]:
            T = frame(
                (1 - t) * start[:3, 3] + t * target[:3, 3],
                start[:3, :3] @ rot(t * rv(start[:3, :3].T @ target[:3, :3])),
            )
            p.append(arm.solve(T, p.q), 1.0)
        p.pause(pause)
    return p.export()["batches"][0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urdf", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    s = json.loads(Path(__file__).with_name("lamp-calibration.json").read_text())
    spec = dict(task="27-05", robot="Dexmate", mode="joint_position", seed=0, version=1)
    with args.output.open("x") as f:
        json.dump(dict(spec=spec, batches=[generate(s, args.urdf)]), f, allow_nan=False)
