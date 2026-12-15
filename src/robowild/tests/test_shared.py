import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest

from robowild.adapter import INDEX, TEMPLATE

shared = runpy.run_path(str(Path(__file__).resolve().parents[1] / "offline/batch.py"))


def recording(task):
    return json.dumps(
        dict(
            spec=dict(
                task=task, robot="Dexmate", mode="joint_position", seed=0, version=1
            ),
            batches=[[[0] * 25]],
        )
    ).encode()


class SharedTest(unittest.TestCase):
    def test_separate_lane_recordings(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "group"
            candidates = {task: recording(task) for task in ("27-02", "27-05")}
            shared["prepare"](candidates, INDEX, TEMPLATE / "tests/pilot.py", root)
            routes = json.loads((root / "routes.json").read_text())
            for task in candidates:
                header = (
                    f"# Task\n\n{INDEX[task]['instruction']}\n\nAttempts: 1\n# Budget"
                )
                lane = shared["route"](header, routes)
                self.assertEqual(lane, task)
                self.assertEqual(
                    json.loads((root / lane / "setup.json").read_text())["task"], task
                )
                self.assertEqual(
                    json.loads((root / lane / "trajectory.json").read_text())["spec"][
                        "task"
                    ],
                    task,
                )
            with self.assertRaises(KeyError):
                shared["route"]("# Task\n\nmissing\n\nAttempts: 1", routes)

    def test_ambiguous_instruction_is_rejected(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "group"
            candidates = {task: recording(task) for task in ("27-02", "27-05")}
            index = dict(INDEX)
            index["27-02"] = index["27-05"]
            with self.assertRaises(ValueError):
                shared["prepare"](candidates, index, TEMPLATE / "tests/pilot.py", root)
            self.assertFalse(root.exists())
