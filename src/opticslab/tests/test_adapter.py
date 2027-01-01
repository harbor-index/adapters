"""Selection and source-integrity checks that do not require Docker or network."""

import tempfile
import unittest
from pathlib import Path

from opticslab.adapter import TOPICS, load_source, select_tasks


class TestSelection(unittest.TestCase):
    def setUp(self):
        self.manifest = {
            "tasks": [
                {"prefix": prefix, "task_id": f"{prefix}_{100 * int(prefix[1:]) + i}"}
                for prefix, count in {**TOPICS, "T20": 16}.items()
                for i in range(count)
            ]
        }

    def names(self, split="test", ids=None, limit=None):
        return [name for name, _ in select_tasks(self.manifest, split, ids, limit)]

    def test_coverage_and_parity(self):
        self.assertEqual(len(self.names()), 40)
        expected = ["t7-01", "t8-01"]
        for topic in ("t10", "t19"):
            expected.extend(f"{topic}-{i:02d}" for i in (1, 5, 9, 13))
        self.assertEqual(self.names("parity"), expected)
        self.assertTrue(set(expected).issubset(self.names()))

    def test_ids_precede_limit_and_keep_manifest_order(self):
        self.assertEqual(self.names(ids=["t19-07", "T8_802"], limit=1), ["t8-03"])
        self.assertEqual(self.names(ids=["t19-1906"]), ["t19-07"])
        with self.assertRaises(ValueError):
            self.names("parity", ids=["t19-02"])
        with self.assertRaises(ValueError):
            self.names(limit=0)

    def test_ordinals_preserve_mapping_across_splits(self):
        full = dict(select_tasks(self.manifest, "test", None, None))
        parity = dict(select_tasks(self.manifest, "parity", None, None))
        for name, task in full.items():
            self.assertNotIn(task["task_id"].split("_")[1], name)
        for name, task in parity.items():
            self.assertEqual(task, full[name])
        self.assertEqual(parity["t10-05"]["task_id"], "T10_1004")

    def test_incomplete_group_rejected(self):
        self.manifest["tasks"].pop(0)
        with self.assertRaises(ValueError):
            self.names()

    def test_corrupt_archive_rejected_before_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "upstream.tar.gz")
            path.write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "digest"):
                load_source(path)
