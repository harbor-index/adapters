"""Focused checks for the fixed parity sample and existing task selectors."""
import contextlib
import io
import json
import tempfile
import unittest
from importlib.resources import files
from pathlib import Path
from unittest.mock import patch

from wtm_bench.adapter import WTMBenchAdapter, load_parity_ids, select_tasks
from wtm_bench.main import main


class SelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        package = files("wtm_bench")
        cls.expected = set(json.loads(package.joinpath("source-lock.json").read_text())["task_ids"])
        cls.ordered = sorted(cls.expected, key=lambda task: int(task.rsplit(".", 1)[1]))
        cls.rows = [{"extra_info": {"task": task}} for task in reversed(cls.ordered)]
        cls.groups = json.loads(package.joinpath("parity-subset.json").read_text())

    def selected(self, **kwargs):
        return [row["extra_info"]["task"] for row in select_tasks(self.rows, self.expected, **kwargs)]

    def test_default_preserves_all_150_in_numeric_order(self):
        self.assertEqual(self.selected(), self.ordered)
        self.assertEqual(len(self.selected()), 150)

    def test_parity_matches_recorded_groups_without_duplicates(self):
        recorded = [task for group in self.groups.values() for task in group]
        selected = self.selected(split="parity")
        self.assertEqual(len(self.groups), 5)
        self.assertTrue(all(len(group) == 3 for group in self.groups.values()))
        self.assertEqual(len(selected), 15)
        self.assertEqual(len(set(selected)), 15)
        self.assertEqual(set(selected), set(recorded))

    def test_limit_keeps_first_numeric_ids(self):
        self.assertEqual(self.selected(limit=3), self.ordered[:3])

    def test_task_ids_keep_numeric_order_and_deduplicate(self):
        chosen = [self.ordered[8], self.ordered[2], self.ordered[8]]
        self.assertEqual(self.selected(task_ids=chosen), [self.ordered[2], self.ordered[8]])

    def test_task_ids_and_limit_still_compose(self):
        chosen = [self.ordered[8], self.ordered[2], self.ordered[5]]
        self.assertEqual(self.selected(task_ids=chosen, limit=2), [self.ordered[2], self.ordered[5]])

    def test_unknown_custom_id_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown task IDs"):
            self.selected(task_ids=["Backward_EnronFuse.999999"])

    def test_unknown_parity_id_is_rejected(self):
        with patch("wtm_bench.adapter.load_parity_ids", return_value=["Backward_EnronFuse.999999"]):
            with self.assertRaisesRegex(ValueError, "Unknown task IDs"):
                self.selected(split="parity")

    def test_invalid_split_and_nonpositive_limits_are_rejected(self):
        for kwargs in [{"split": "unknown"}, {"limit": 0}, {"limit": -1}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.selected(**kwargs)

    def test_conflicts_fail_before_reading_inputs_or_overwriting_output(self):
        for selectors in [{"limit": 1}, {"task_ids": [self.ordered[0]]},
                          {"task_ids": [self.ordered[0]], "limit": 1}]:
            with self.subTest(selectors=selectors), tempfile.TemporaryDirectory() as temp:
                marker = Path(temp) / "preserve.txt"
                marker.write_text("keep")
                adapter = WTMBenchAdapter(temp, "missing-source", "missing.parquet",
                                          split="parity", overwrite=True, **selectors)
                with self.assertRaisesRegex(ValueError, "cannot be combined"):
                    adapter.run()
                self.assertEqual(marker.read_text(), "keep")

    def test_malformed_or_duplicate_subset_is_rejected(self):
        duplicate = {key: list(value) for key, value in self.groups.items()}
        first = next(iter(duplicate.values()))
        first[1] = first[0]
        for groups in [{}, {"cells": []}, duplicate]:
            with self.subTest(groups=groups), tempfile.TemporaryDirectory() as temp:
                (Path(temp) / "parity-subset.json").write_text(json.dumps(groups))
                with patch("wtm_bench.adapter.files", return_value=Path(temp)):
                    with self.assertRaises(ValueError):
                        load_parity_ids()

    def test_cli_forwards_parity_and_legacy_selectors(self):
        required = ["--output-dir", "out", "--upstream-dir", "source", "--bench-parquet", "bench.parquet"]
        for extra, split, limit in [([], "bench", None), (["--split", "parity"], "parity", None),
                                   (["--task-ids", self.ordered[0], "--limit", "1"], "bench", 1)]:
            with self.subTest(extra=extra), patch("wtm_bench.main.WTMBenchAdapter") as adapter:
                main(required + extra)
                self.assertEqual(adapter.call_args.kwargs["split"], split)
                self.assertEqual(adapter.call_args.kwargs["limit"], limit)
                adapter.return_value.run.assert_called_once_with()

    def test_cli_conflicts_are_usage_errors(self):
        required = ["--output-dir", "out", "--upstream-dir", "source", "--bench-parquet", "bench.parquet"]
        for extra in [["--limit", "1"], ["--task-ids", self.ordered[0]]]:
            with self.subTest(extra=extra), patch("wtm_bench.main.WTMBenchAdapter") as adapter:
                error = io.StringIO()
                with contextlib.redirect_stderr(error), self.assertRaises(SystemExit) as raised:
                    main(required + ["--split", "parity"] + extra)
                self.assertEqual(raised.exception.code, 2)
                self.assertIn("cannot be combined", error.getvalue())
                adapter.assert_not_called()


if __name__ == "__main__":
    unittest.main()
