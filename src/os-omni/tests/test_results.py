"""Recompute the reported metrics from the sanitized, per-episode ledger."""

import csv
import json
import math
import statistics
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class EvidenceTests(unittest.TestCase):
    def test_complete_pairs_only(self):
        (experiment,) = json.loads((ROOT / "parity_experiment.json").read_text())
        (metric,) = experiment["metrics"]
        with (ROOT / "evidence/gui-results.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        tasks = {r["task"] for r in rows}
        self.assertEqual(len(tasks), experiment["parity_benchmark_size"])
        scores = {}
        for row in rows:
            key = int(row["run"]), row["task"], row["side"]
            self.assertNotIn(key, scores)
            self.assertIn(row["side"], {"native", "harbor"})
            self.assertRegex(row["result_sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(0 < int(row["steps"]) <= 300)
            if int(row["plan_notices"]):
                self.assertEqual(row["score"], "")
                scores[key] = None
            else:
                self.assertIn(row["score"], ("0", "1"))
                scores[key] = int(row["score"])
        complete = [
            run
            for run in sorted({k[0] for k in scores})
            if all(
                scores.get((run, task, side)) is not None
                for task in tasks
                for side in ("harbor", "native")
            )
        ]
        self.assertEqual(len(complete), experiment["number_of_runs"])
        for side, label in (("native", "original"), ("harbor", "harbor")):
            rates = [
                100 * sum(scores[run, t, side] for t in tasks) / len(tasks)
                for run in complete
            ]
            self.assertEqual(rates, metric[f"{label}_runs"])
            sem = statistics.stdev(rates) / math.sqrt(len(rates))
            self.assertEqual(metric[label], f"{statistics.mean(rates):.4f} ± {sem:.4f}")
            self.assertIn(metric[label], (ROOT / "README.md").read_text())

    def test_supplemental_run_replaces_only_unscored_attempts(self):
        with (ROOT / "evidence/gui-results.csv").open() as stream:
            rows = [r for r in csv.DictReader(stream) if r["run"] == "3"]
        tasks = {r["task"] for r in rows}
        self.assertEqual(len(tasks), 48)
        scores = {(r["task"], r["side"]): r["score"] for r in rows}
        missing = {
            (r["task"], r["side"]): r["result_sha256"]
            for r in rows
            if int(r["plan_notices"])
        }
        self.assertEqual(len(missing), 19)
        with (ROOT / "evidence/gui-run3-retries.csv").open() as stream:
            retries = list(csv.DictReader(stream))
        for row in retries:
            key = row["task"], row["side"]
            self.assertEqual(row["run"], "3")
            self.assertEqual(scores[key], "")
            self.assertEqual(row["replaced_unscored_sha256"], missing.pop(key))
            self.assertRegex(row["result_sha256"], r"^[0-9a-f]{64}$")
            self.assertNotEqual(row["result_sha256"], row["replaced_unscored_sha256"])
            self.assertEqual(row["plan_notices"], "0")
            self.assertTrue(0 < int(row["steps"]) <= 300)
            scores[key] = row["score"]
        self.assertFalse(missing)
        self.assertEqual(Counter(r["score"] for r in retries), {"1": 17, "0": 2})
        pairs = Counter((scores[t, "harbor"], scores[t, "native"]) for t in tasks)
        self.assertEqual(
            pairs, {("1", "1"): 35, ("1", "0"): 3, ("0", "1"): 1, ("0", "0"): 9}
        )

    def test_oracle_coverage_excludes_exceptions(self):
        with (ROOT / "evidence/oracle-kvm.csv").open() as stream:
            passed = {
                r["task"]
                for r in csv.DictReader(stream)
                if r["valid"] == "True" and not r["error"] and r["score"] == "1.0"
            }
        with (ROOT / "evidence/gui-results.csv").open() as stream:
            self.assertEqual(passed, {r["task"] for r in csv.DictReader(stream)})
