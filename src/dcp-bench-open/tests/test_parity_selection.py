from collections import Counter
import json
from pathlib import Path
import unittest

from dcp_bench_open.adapter import PACKAGE, PILOT, UPSTREAM_COMMIT


class TestParitySelection(unittest.TestCase):
    def test_published_selection_matches_the_generator(self):
        evidence = Path(__file__).resolve().parents[1] / "evidence/parity-selection.json"
        selection = json.loads(evidence.read_text())
        sample = json.loads((PACKAGE / "parity-sample.json").read_text())
        rows = selection["problems"]
        self.assertEqual(selection["benchmark_commit"], UPSTREAM_COMMIT)
        self.assertEqual(sample["benchmark_commit"], UPSTREAM_COMMIT)
        self.assertEqual(
            [(row["problem"], row["instances"]) for row in rows],
            [(row["problem"], row["instance_ids"]) for row in sample["problems"]],
        )
        self.assertEqual([row["slot"] for row in rows], list(range(1, 13)))
        self.assertEqual(tuple(row["problem"] for row in rows if row["pilot"]), PILOT)
        self.assertEqual(Counter(row["objective"] for row in rows), selection["objective_counts"])
        self.assertEqual(sum(len(set(row["instances"])) for row in rows), selection["distinct_instances"])
