import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from robowild.adapter import NATIVE, RECORDINGS, SETUPS, RoboWildAdapter


class NativeLibraryTest(unittest.TestCase):
    def test_every_bundled_solution_is_reproducible_and_isolated(self):
        self.assertEqual(
            set(NATIVE),
            {p.stem for p in RECORDINGS.glob("*.json") if p.name != "manifest.json"},
        )
        self.assertTrue(NATIVE.keys() <= SETUPS.keys())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            RoboWildAdapter(root, task_ids=list(NATIVE)).run()
            for name, info in NATIVE.items():
                task = root / name
                path = task / "solution/trajectory.json"
                self.assertEqual(list(task.rglob("trajectory.json")), [path])
                self.assertEqual(
                    hashlib.sha256(path.read_bytes()).hexdigest(), info["sha256"]
                )
                self.assertEqual(
                    sum(map(len, json.loads(path.read_text())["batches"])),
                    info["steps"],
                )
                self.assertFalse((task / "recordings").exists())
                self.assertFalse((task / "offline").exists())

    def test_bad_digest_stops_generation(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(NATIVE, {"01-01-dexmate": {"sha256": "invalid"}}),
        ):
            with self.assertRaisesRegex(ValueError, "Changed native recording"):
                RoboWildAdapter(Path(tmp)).run()
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_requested_missing_solution_aborts_entire_batch(self):
        missing = next(k for k in SETUPS if k not in NATIVE)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "Supply a trajectory"):
                RoboWildAdapter(Path(tmp), task_ids=[next(iter(NATIVE)), missing]).run()
            self.assertFalse(list(Path(tmp).iterdir()))
