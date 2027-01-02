import json
import unittest
from pathlib import Path

from sol_execbench.summarize_parity import summarize, unique


class AggregateChecks(unittest.TestCase):
    def setUp(self):
        self.inputs = {
            "tasks": ["red", "blue"],
            "rounds": [
                {"original": {"red": 1, "blue": 0}, "harbor": {"red": 0, "blue": 1}},
                {"original": {"red": 1, "blue": 1}, "harbor": {"red": 0, "blue": 1}},
            ],
        }

    def test_published_scope_and_scores(self):
        root = Path(__file__).resolve().parents[1]
        (metadata,) = json.loads((root / "adapter_metadata.json").read_text())
        (standard,) = metadata["harbor_adapter"]
        self.assertEqual(metadata["original_benchmark"][0]["size"], 235)
        self.assertEqual(standard["adapted_benchmark_size"], 216)
        entries = json.loads(
            (root / "parity_experiment.json").read_text(), object_pairs_hook=unique
        )
        self.assertTrue(entries)
        for entry in entries:
            for field in ("adapted_benchmark_size", "parity_benchmark_size"):
                self.assertEqual(entry[field], standard[field])
            runs = entry["number_of_runs"]
            if entry["parity_benchmark_size"] == 0:
                self.assertEqual(runs, 0)
                self.assertEqual(entry["parity_between"], "Pending matched runs")
            else:
                self.assertGreaterEqual(runs, 2)
            for metric in entry["metrics"]:
                for side in ("original", "harbor"):
                    self.assertEqual(len(metric[side + "_runs"]), runs)
                    if runs == 0:
                        self.assertIsNone(metric[side])
                    else:
                        self.assertTrue(metric[side])

    def test_touching_ranges_and_sem(self):
        summary = summarize(self.inputs)
        self.assertTrue(summary["run_ranges_overlap"])
        self.assertAlmostEqual(summary["original"]["sample_sem_pp"], 25)
        self.assertEqual(
            summary["one_sided_passes_by_round"][0],
            {"original_only": 1, "harbor_only": 1},
        )
        self.assertNotIn("blue", json.dumps(summary))

    def test_no_overlap(self):
        self.inputs["rounds"][0]["original"]["blue"] = 1
        self.assertFalse(summarize(self.inputs)["run_ranges_overlap"])

    def test_missing_or_invalid(self):
        for case in (
            {"blue": 1},
            {"red": 1, "blue": None},
            {"red": 1, "blue": 2},
            {"red": True, "blue": 1},
        ):
            self.inputs["rounds"][1]["original"] = case
            with self.assertRaises(ValueError):
                summarize(self.inputs)

    def test_duplicate_or_single(self):
        with self.assertRaises(ValueError):
            json.loads('{"task":1,"task":0}', object_pairs_hook=unique)
        self.inputs["rounds"].pop()
        with self.assertRaises(ValueError):
            summarize(self.inputs)


if __name__ == "__main__":
    unittest.main()
