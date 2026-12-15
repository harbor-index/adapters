"""Only exercise packaging here. Synthetic rows are never scored or shipped."""

import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
import unittest
from collections import Counter

from robowild.adapter import INDEX, SETUPS, RoboWildAdapter, parity_ids


class InventoryTest(unittest.TestCase):
    def test_parity_sample(self):
        ids = parity_ids()
        self.assertEqual(ids, parity_ids())
        self.assertEqual(len(ids), 76)
        self.assertEqual(len({SETUPS[k][0] for k in ids}), 76)
        self.assertEqual(
            Counter(k[:2] for k in ids), {f"{i:02d}": 2 for i in range(1, 39)}
        )

    def test_every_setup_round_trips(self):
        self.assertEqual(len(INDEX), 239)
        self.assertEqual(len(SETUPS), 341)
        widths = {"Dexmate": 25, "Aloha": 17, "franka_mobile": 12, "G1Dex3": 115}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, (task, robot, mode) in SETUPS.items():
                data = dict(
                    spec=dict(task=task, robot=robot, mode=mode, seed=0, version=1),
                    batches=[[[0.0] * widths[robot]]],
                )
                (root / f"{name}.json").write_text(json.dumps(data))
            with contextlib.redirect_stdout(io.StringIO()):
                RoboWildAdapter(
                    root / "out", task_ids=list(SETUPS), trajectory=root
                ).run()
            for name, (task, robot, mode) in SETUPS.items():
                d = root / "out" / name
                config = tomllib.loads((d / "task.toml").read_text())
                self.assertEqual(config["task"]["name"], f"robowild/{name}")
                self.assertTrue(config["metadata"]["oracle_trajectory_available"])
                self.assertEqual(config["metadata"]["robot"], robot)
                self.assertEqual(config["metadata"]["task_id"], task)
                self.assertEqual(
                    (d / "instruction.md").read_text(),
                    INDEX[task]["instruction"] + "\n",
                )
                self.assertEqual(
                    json.loads((d / "tests/setup.json").read_text()),
                    dict(robot=robot, task=task, limit=INDEX[task]["limit"]),
                )
                self.assertEqual(
                    (d / "solution/trajectory.json").read_bytes(),
                    (root / f"{name}.json").read_bytes(),
                )

    def test_batch_preflight_rejects_wrong_robot_before_packaging(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            destination = root / "out"
            for name in ("01-01-dexmate", "01-01-aloha"):
                data = dict(
                    spec=dict(
                        task="01-01",
                        robot="Dexmate",
                        mode="joint_position",
                        seed=0,
                        version=1,
                    ),
                    batches=[[[0.0] * 25]],
                )
                (root / f"{name}.json").write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                RoboWildAdapter(
                    destination,
                    task_ids=["01-01-dexmate", "01-01-aloha"],
                    trajectory=root,
                ).run()
            self.assertFalse(destination.exists())
