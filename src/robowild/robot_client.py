"""Public Python client copied to the sandbox as /workspace/robot.py."""

import fcntl
import json
from pathlib import Path
import time

ROOT = Path(__file__).parent


class Robot:
    def _call(self, tool, **args):
        with (ROOT / ".robot.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            request = ROOT / ".robot-request"
            reply = ROOT / ".robot-reply"
            if request.exists() or reply.exists():
                raise RuntimeError("Previous request still pending or uncollected")
            tmp = ROOT / ".robot-tmp"
            tmp.write_text(json.dumps(dict(tool=tool, args=args), allow_nan=False))
            tmp.replace(request)
            deadline = time.monotonic() + 240
            while not reply.exists():
                if time.monotonic() > deadline:
                    raise TimeoutError(
                        "Robot reply timed out. Do not repeat the motion."
                    )
                time.sleep(0.1)
            result = json.loads(reply.read_text())
            reply.unlink()
            if "error" in result:
                raise ValueError(result["error"])
            return result["result"]

    def step(self, actions):
        return self._call("step", actions=actions)

    def get_scene_state(self, **kwargs):
        return self._call("get_scene_state", **kwargs)

    def get_robot_state(self):
        return self._call("get_robot_state")

    def solve_ik(self, **kwargs):
        return self._call("solve_ik", **kwargs)

    def plan_motion(self, **kwargs):
        return self._call("plan_motion", **kwargs)

    def sensors_to_collision_world(self, **kwargs):
        return self._call("sensors_to_collision_world", **kwargs)

    def get_camera_point_3d(self, **kwargs):
        return self._call("get_camera_point_3d", **kwargs)

    def done(self):
        return self._call("done")


robot = Robot()
