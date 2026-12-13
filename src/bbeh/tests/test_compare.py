"""Offline checks for the parity summary using synthetic binary scores."""

import json
import math
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.compare import summarize


class CompareTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.left, self.right = self.root / "original", self.root / "harbor"
        self.left.mkdir()
        self.right.mkdir()
        self.ids = [f"bbeh-mini-{i:04d}" for i in range(10, 461, 10)]
        self.write_runs(self.left, [0, 23, 46])
        self.write_runs(self.right, [23, 23, 46])

    def write_runs(self, directory, counts):
        for n, count in enumerate(counts, start=1):
            scores = {key: int(i < count) for i, key in enumerate(self.ids)}
            (directory / f"{n}.json").write_text(json.dumps(scores), encoding="utf-8")

    def test_manifest_cli_and_paired_statistics(self):
        manifest = self.root / "ids.json"
        manifest.write_text(json.dumps(self.ids), encoding="utf-8")
        script = Path(__file__).resolve().parents[1] / "scripts" / "compare.py"
        output = subprocess.check_output(
            [sys.executable, script, self.left, self.right, "--manifest", manifest], text=True
        )
        result = json.loads(output)
        self.assertEqual(result, summarize(self.left, self.right, self.ids))
        self.assertEqual(result["tasks_per_run"], 46)
        self.assertEqual(result["run_order"], ["1.json", "2.json", "3.json"])
        self.assertEqual(result["original_runs"], [0, 0.5, 1])
        self.assertEqual(result["harbor_runs"], [0.5, 0.5, 1])
        self.assertEqual(result["original"]["mean"], 0.5)
        self.assertAlmostEqual(result["original"]["sample_sem"], math.sqrt(1 / 12))
        self.assertAlmostEqual(result["harbor"]["sample_sem"], 1 / 6)
        self.assertAlmostEqual(result["paired_run_mse"], 1 / 12)
        self.assertAlmostEqual(result["discordance_rate"], 1 / 6)
        self.assertEqual(result["discordant_runs_by_task"][self.ids[0]], ["1.json"])
        self.assertEqual(result["discordant_runs_by_task"][self.ids[-1]], [])

    def test_overlap_includes_ties(self):
        self.write_runs(self.left, [0, 1, 2])
        self.write_runs(self.right, [2, 3, 4])
        self.assertTrue(summarize(self.left, self.right, self.ids)["ranges_overlap"])
        self.write_runs(self.right, [3, 4, 5])
        self.assertFalse(summarize(self.left, self.right, self.ids)["ranges_overlap"])

    def test_missing_or_unpaired_run(self):
        (self.right / "1.json").rename(self.right / "4.json")
        with self.assertRaisesRegex(ValueError, "identical filenames"):
            summarize(self.left, self.right, self.ids)
        (self.right / "4.json").unlink()
        with self.assertRaisesRegex(ValueError, "three JSON files"):
            summarize(self.left, self.right, self.ids)

    def test_bad_manifest_or_incomplete_run(self):
        for ids in ([], ["bad"], [None], self.ids * 2, self.ids[:-1]):
            with self.subTest(count=len(ids)), self.assertRaises(ValueError):
                summarize(self.left, self.right, ids)

    def test_duplicate_keys_and_invalid_scores(self):
        path = self.right / "1.json"
        path.write_text('{"bbeh-mini-0010":0,"bbeh-mini-0010":1}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duplicate task key"):
            summarize(self.left, self.right, self.ids)
        scores = dict.fromkeys(self.ids, 1)
        for value in (True, None, 0.5, "1", -1, 2):
            scores[self.ids[0]] = value
            path.write_text(json.dumps(scores), encoding="utf-8")
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "nonbinary"):
                summarize(self.left, self.right, self.ids)
