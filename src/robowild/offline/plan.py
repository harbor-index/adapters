"""Offline motion planning for the Dexmate 01-01 seed-zero scene.

Reads static calibration from a separate development simulation. Emits native
commands only. Requires numpy and scipy on the authoring host.
"""

import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import numpy as np
from scipy.spatial.transform import Rotation
from scipy.optimize import least_squares

SPEC = dict(task="01-01", robot="Dexmate", mode="joint_position", seed=0, version=1)
TIP = 0.179
ARM = [16, 17, 18, *range(8, 15)]


def frame(x, Q):
    T = np.eye(4)
    T[:3, :3] = Q
    T[:3, 3] = x
    return T


def pose(a):
    return frame(a[:3], Rotation.from_quat(a[3:]).as_matrix())


def shift(*x):
    return frame(x, np.eye(3))


def rot(x):
    return Rotation.from_rotvec(x).as_matrix()


def rv(M):
    return Rotation.from_matrix(M).as_rotvec()


def vec(s):
    return np.fromstring(s, sep=" ")


class Arm:
    """Torso and selected arm in the base frame. Joint angles are in radians."""

    def __init__(self, urdf, side="R"):
        if side not in ("R", "L"):
            raise ValueError("Expected R or L")
        self.indices = ARM if side == "R" else [16, 17, 18, *range(7)]
        self.gripper = 15 if side == "R" else 7
        joints = {
            j.find("child").get("link"): j for j in ET.parse(urdf).findall("joint")
        }
        chain = []
        link = f"{side}_gripper_base"
        bounds = []
        names = []
        while link in joints:
            j = joints[link]
            link = j.find("parent").get("link")
            o = j.find("origin")
            T = frame(
                vec(o.get("xyz")),
                Rotation.from_euler("xyz", vec(o.get("rpy"))).as_matrix(),
            )
            axis = None
            if j.get("type") != "fixed":
                names.insert(0, j.get("name"))
                axis = vec(j.find("axis").get("xyz"))
                bounds.insert(
                    0, [float(j.find("limit").get(k)) for k in ("lower", "upper")]
                )
            chain.insert(0, (T, axis))
        if names != [f"torso_j{i}" for i in range(1, 4)] + [
            f"{side}_arm_j{i}" for i in range(1, 8)
        ]:
            raise ValueError("Wrong Dexmate joint order")
        self.chain = chain
        self.lower, self.upper = np.array(bounds).T

    def fk(self, q):
        T = np.eye(4)
        k = 0
        for offset, axis in self.chain:
            T = T @ offset
            if axis is not None:
                T[:3, :3] = T[:3, :3] @ rot(axis * q[k])
                k += 1
        return T @ shift(0, 0, TIP)

    def solve(self, target, q):
        # Bias toward the last posture to keep adjacent waypoints continuous.
        weights = np.r_[2.0, 2.0, 2.0, np.ones(7)]

        def residual(v):
            M = self.fk(v)
            return np.r_[
                M[:3, 3] - target[:3, 3],
                0.22 * rv(M[:3, :3].T @ target[:3, :3]),
                0.002 * weights * (v - q),
            ]

        result = least_squares(
            residual,
            q,
            bounds=(self.lower + 0.002, self.upper - 0.002),
            max_nfev=60,
            ftol=1e-6,
            gtol=1e-7,
        )
        if np.linalg.norm(result.fun[:6]) > 0.002:
            raise ValueError("Unreachable waypoint")
        return result.x


def grasp_target(base, s):
    # Centre and long axis of the leather tag from the asset's convex hull.
    T = base @ pose(s["key_ring"]["ring"])
    c = (T @ np.r_[-0.0054754, -0.00973645, -0.03056875, 1])[:3]
    a = T[:3, :3] @ np.array([0.27175, 0.33147, 0.90348])
    theta = np.arctan2(-a[0], -a[1])
    x = np.array([np.cos(theta), -np.sin(theta), 0])
    z = np.array([0, 0, -1])
    return frame(c + a * (-0.006), np.stack([x, np.cross(z, x), z], axis=1))


def destination(base, s, clearance):
    # Keep the measured ring offset while pointing the wrist toward the wall.
    tip = pose(s["robot"]["R_gripper_base"]) @ shift(0, 0, TIP)
    ring = pose(s["key_ring"]["ring"]) @ shift(0.00000649, 0.00020412, -0.00000026)
    offset = np.linalg.inv(tip) @ ring
    hook = (
        base
        @ np.array(
            [
                -2.540506687 + 1.1 * 0.077531397,
                2.527469053 + 1.1 * 0.06930596,
                1.436265528 + 1.1 * 0.01016157866,
                1,
            ]
        )
    )[:3]
    orientation = rot([0, 0.32, 0]) @ np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]])
    return frame(hook - [clearance, 0, 0] - orientation @ offset[:3, 3], orientation)


class Plan:
    def __init__(self, arm, hold):
        self.arm = arm
        self.rows = [np.array(hold, dtype=float)]

    @property
    def q(self):
        return self.rows[-1][self.arm.indices]

    def append(self, q, grip):
        a = self.rows[-1].copy()
        a[self.arm.indices] = q
        a[self.arm.gripper] = grip
        self.rows.append(a)

    def pause(self, n=1):
        for _ in range(n):
            self.rows.append(self.rows[-1].copy())

    def joints(self, T, grip, n):
        u = self.arm.solve(T, self.q)
        for q, g in zip(
            np.linspace(self.q, u, n + 1)[1:],
            np.linspace(self.rows[-1][self.arm.gripper], grip, n + 1)[1:],
        ):
            self.append(q, g)

    def move(self, U, n, grip=0.939, height=0):
        T = self.arm.fk(self.q)
        for j in range(1, n + 1):
            t = j / n if height else np.linspace(0, 1, n + 1)[j]
            pos = T[:3, 3] * (1 - t) + U[:3, 3] * t
            pos[2] += height * np.sin(np.pi * t)
            V = frame(pos, T[:3, :3] @ rot(t * rv(T[:3, :3].T @ U[:3, :3])))
            self.append(self.arm.solve(V, self.q), grip)

    def relative(self, mm, n, grip=0.939, settle=1):
        T = self.arm.fk(self.q)
        T[:3, 3] += np.array(mm) * 0.001
        self.move(T, n, grip)
        self.pause(settle)

    def export(self):
        a = np.array(self.rows)
        if (
            not np.isfinite(a).all()
            or a.shape[1] != 25
            or np.max(abs(np.diff(a, axis=0))) > 1
        ):
            raise ValueError("Invalid Dexmate commands")
        return dict(spec=SPEC, batches=[a[1:].tolist()])


def generate(urdf, calibration):
    data = json.loads(calibration.read_text())
    s = data["initial"]
    base = np.linalg.inv(pose(s["robot"]["base"]))
    target = grasp_target(base, s)
    p = Plan(Arm(urdf), data["hold"])
    p.joints(shift(0, 0, 0.045) @ target, 0.79, 13)
    p.pause()
    p.move(shift(0.018, 0.004, -0.004) @ target, 4, 0.8)
    p.pause()
    # Swing the unused arm clear of the counter while repositioning.
    p.joints(shift(0, 0, 0.035) @ target, 0.8, 3)
    p.pause(4)
    for i, x in enumerate(p.rows[-7:]):
        x[4] += min(i + 1, 6) * 0.21
    p.relative([-1, -2, -34], 3, 0.82)
    q = p.arm.solve(shift(0, 0, -0.0036) @ p.arm.fk(p.q), p.q)
    for g in [0.84, 0.886, 0.922, 0.93]:
        p.append(q, g)
    p.relative([0, 0, 52], 5)
    p.move(destination(base, data["lift"], 0.102), 26, height=0.095)
    p.pause()
    p.move(destination(base, data["carry"], 0.024), 5)
    p.pause()
    p.relative([21, 0, 1], 4, settle=2)
    # Seat the ring, release the tag and withdraw the open fingers.
    p.relative([5, 0, -1], 2, settle=2)
    for grip in [0.895, 0.84, 0.8, 0.8]:
        p.append(p.q, grip)
    p.relative([-90, 0, -15], 6, grip=0.8, settle=2)
    return p.export()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urdf", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--calibration", type=Path, default=Path(__file__).with_name("calibration.json")
    )
    args = parser.parse_args()
    result = generate(args.urdf, args.calibration)
    with args.out.open("x") as f:
        json.dump(result, f, allow_nan=False)
