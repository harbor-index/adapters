"""Public editable SDK entrypoint and sandbox-side transport for Harbor."""

import json
from pathlib import Path
import signal
import sys

ROOT = Path(__file__).parent
CONTROL = ROOT / ".harness"


def read_request():
    # Limit the idle wait so the host can notice a model exiting without done.
    def idle(*_):
        raise TimeoutError

    signal.signal(signal.SIGALRM, idle)
    signal.alarm(5)
    try:
        stream = (CONTROL / "request.fifo").open("rb")
    except TimeoutError:
        return
    finally:
        signal.alarm(0)
    with stream:
        item = json.loads(stream.readline())
    (CONTROL / "current").write_text(json.dumps(item["id"]))
    print(json.dumps(dict(tool=item["name"], args=item["arguments"])))


def write_reply():
    reply = json.loads((ROOT / ".robot-reply").read_text())
    response = dict(
        id=json.loads((CONTROL / "current").read_text()), ok="error" not in reply
    )
    if response["ok"]:
        response["result"] = reply["result"]
    else:
        error = reply["error"]
        if isinstance(error, str):
            error = dict(message=error)
        response["error"] = dict(
            type="RobotError",
            message=error["message"],
            code=error.get("code", "invalid_argument"),
            details=error.get("details", {}),
            execution_started=False,
        )
    with (CONTROL / "response.fifo").open("wb") as stream:
        stream.write(json.dumps(response, allow_nan=False).encode() + b"\n")


if __name__ == "__main__":
    {"read": read_request, "reply": write_reply}[sys.argv[1]]()
else:
    from robot_sdk import Robot, RobotError as RobotError

    robot = Robot(
        CONTROL,
        [
            "get_scene_state",
            "get_robot_state",
            "step",
            "solve_ik",
            "plan_motion",
            "get_camera_point_3d",
            "sensors_to_collision_world",
            "done",
        ],
    )
