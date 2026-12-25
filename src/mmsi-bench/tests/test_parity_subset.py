"""Tests for the fixed parity subset: questions drawn by category, in proportion."""

import importlib.util
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path

PARITY = Path(__file__).resolve().parents[1] / "parity"
SUBSET_FILE = Path(__file__).resolve().parents[1] / "src" / "mmsi_bench" / "parity_subset.txt"

# Questions per category in the 1,000 tasks (metadata.category in task.toml).
COUNTS = {
    "Attribute (Appr.)": 66,
    "Attribute (Meas.)": 64,
    "MSR": 198,
    "Motion (Cam.)": 74,
    "Motion (Obj.)": 76,
    "Positional Relationship (Cam.–Cam.)": 93,
    "Positional Relationship (Cam.–Obj.)": 86,
    "Positional Relationship (Cam.–Reg.)": 83,
    "Positional Relationship (Obj.–Obj.)": 94,
    "Positional Relationship (Obj.–Reg.)": 85,
    "Positional Relationship (Reg.–Reg.)": 81,
}


def load_make_subset():
    spec = importlib.util.spec_from_file_location("make_subset", PARITY / "make_subset.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def synthetic_categories() -> dict[int, str]:
    categories, index = {}, 0
    for name, n in COUNTS.items():
        for _ in range(n):
            categories[index] = name
            index += 1
    return categories


class QuotaTests(unittest.TestCase):
    def test_quotas_follow_the_category_shares(self):
        # Floors of 100 * n / 1000, plus one for the five largest remainders.
        self.assertEqual(load_make_subset().quotas(COUNTS, 100), {
            "Attribute (Appr.)": 7,
            "Attribute (Meas.)": 6,
            "MSR": 20,
            "Motion (Cam.)": 7,
            "Motion (Obj.)": 8,
            "Positional Relationship (Cam.–Cam.)": 9,
            "Positional Relationship (Cam.–Obj.)": 9,
            "Positional Relationship (Cam.–Reg.)": 8,
            "Positional Relationship (Obj.–Obj.)": 9,
            "Positional Relationship (Obj.–Reg.)": 9,
            "Positional Relationship (Reg.–Reg.)": 8,
        })

    def test_quotas_sum_to_the_size(self):
        quotas = load_make_subset().quotas({"a": 1, "b": 1, "c": 1}, 2)
        self.assertEqual(sum(quotas.values()), 2)
        self.assertEqual(quotas, {"a": 1, "b": 1, "c": 0})  # ties go to the earlier name


class SelectTests(unittest.TestCase):
    def test_selection_is_stratified_and_repeatable(self):
        module = load_make_subset()
        categories = synthetic_categories()
        chosen = module.select_subset(categories, size=100, seed=0)
        self.assertEqual(chosen, module.select_subset(categories, size=100, seed=0))
        self.assertEqual(chosen, sorted(set(chosen)))
        self.assertEqual(Counter(categories[i] for i in chosen), Counter(module.quotas(COUNTS, 100)))
        self.assertNotEqual(chosen, module.select_subset(categories, size=100, seed=1))

    def test_reads_categories_from_generated_tasks(self):
        module = load_make_subset()
        with tempfile.TemporaryDirectory() as tmp:
            for index, category in [(4, "MSR"), (12, "Motion (Cam.)")]:
                task = Path(tmp) / f"mmsi-bench-{index}"
                task.mkdir()
                (task / "task.toml").write_text(
                    f'[metadata]\ncategory = "{category}"\nsource_index = {index}\n', encoding="utf-8"
                )
            self.assertEqual(module.read_categories(Path(tmp)), {4: "MSR", 12: "Motion (Cam.)"})


class CommittedSubsetTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("MMSI_DATASET"), "Set MMSI_DATASET to the generated tasks")
    def test_committed_subset_matches_the_generated_tasks(self):
        module = load_make_subset()
        chosen = module.select_subset(module.read_categories(Path(os.environ["MMSI_DATASET"])))
        self.assertEqual(chosen, [int(x) for x in SUBSET_FILE.read_text().split()])


if __name__ == "__main__":
    unittest.main()
