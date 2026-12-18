"""Reconstruct the seed-zero Dexmate calendar motion from measured waypoints."""

import argparse
import json
from pathlib import Path
import numpy as np
from plan import Arm, Plan, frame, pose, rot, shift


def orientation(tilt):
    return (
        rot([0, 0, -0.14])
        @ rot([0, tilt, 0])
        @ np.array([[0, 0, 1], [-1, 0, 0], [0, -1, 0]])
    )


def generate(urdf, data):
    base = np.linalg.inv(pose(data["base"]))

    def edge(key):
        return (base @ pose(data[key]) @ shift(0, -0.03754, -0.14955))[:3, 3]

    hold = np.array(data["hold"])
    p = Plan(Arm(urdf), hold)
    # The other arm stays clear of the shelf while the torso bends.
    p.joints(
        frame(edge("initial_page") + [-0.042, 0.005, 0.008], orientation(0.56)), 1.0, 14
    )
    p.pause(3)
    for i, x in enumerate(p.rows[1:]):
        t = min((i + 1) / 14, 1)
        x[:7] = (1 - t) * hold[:7] + t * np.array(
            [1.8, 0.45, -0.2, -2.7, -0.32, 1.1, -0.2]
        )
        x[7] = 0.85 * t

    def segments(waypoints):
        for dx, dy, dz, steps, settle in waypoints:
            p.relative([dx, dy, dz], steps, 1.0, settle=settle)

    # Preserve the exploratory edge contacts, since they shift the stand.
    segments(
        [
            (31, -4, -16.2, 5, 2),
            (4.9, -0.7, -1.7, 3, 1),
            (-0.6, 0, 9, 4, 0),
            (-7, 1, -11.3, 3, 1),
        ]
    )
    p.move(
        frame(edge("after_contact") + [-0.028, 0.003, -0.011], orientation(0.99)),
        6,
        1.0,
    )
    p.pause(2)
    segments(
        [
            (18.5, -2.6, -1, 5, 2),
            (1.55, -0.2, 6.1, 4, 1),
            (-21, 3, 8, 5, 1),
            (11, -1.5, 10, 4, 1),
            (-50, 7, 17, 6, 1),
        ]
    )
    # Low passes work the paper away from the backing.
    target = p.arm.fk(p.q)
    target[:3, 3] = [0.689, -0.195, 0.719]
    p.move(target, 5, 1.0)
    p.pause()
    segments(
        [
            (19, -2.7, 0, 5, 1),
            (5, -0.7, 0, 2, 0),
            (-1, 0, 17, 4, 0),
            (-36, 5, 9, 7, 0),
            (-44, 6, 26, 7, 0),
            (61, -8, -16, 5, 1),
            (-30, 4, -32, 4, 1),
            (53, -7, 0, 6, 1),
            (-22, 3, 10, 5, 0),
            (-30, 4, 14, 5, 0),
        ]
    )
    # Flatten the wrist, slip under the page and follow its hinge arc.
    p.move(frame([0.652, -0.19, 0.728], orientation(0.29)), 9, 1.0)
    p.pause()
    segments(
        [
            (43, -6, -4.5, 7, 1),
            (-36, 5, 63, 9, 1),
            (-27, 4, 36, 4, 0),
            (-12, 2, 49, 5, 1),
            (10, -1, 50, 5, 0),
            (32, -4, 43, 5, 1),
            (55, -7, 33, 5, 0),
            (65, -9, 9, 5, 1),
            (-112, 15, -20, 7, 2),
        ]
    )
    result = p.export()
    result["spec"] = dict(result["spec"], task="27-02")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urdf", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = json.loads(Path(__file__).with_name("page-calibration.json").read_text())
    result = generate(args.urdf, data)
    with args.output.open("x") as f:
        json.dump(result, f, allow_nan=False)
