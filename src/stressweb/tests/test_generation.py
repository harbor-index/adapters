"""Offline regression checks for task selection and CLI split forwarding."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from stressweb import adapter as generation
from stressweb.main import main


class GenerationChecks(unittest.TestCase):
    def setUp(self):
        # Selecting tasks must not fetch assets or generate directories.
        self.network = patch.object(
            generation, "urlopen", side_effect=AssertionError("Unexpected download")
        )
        self.network.start()
        self.addCleanup(self.network.stop)
        self.ids = list(generation.TASKS)

    def adapter(self, **kwargs):
        return generation.StressWebAdapter("unused-output", "unused-cache", **kwargs)

    def test_published_splits_cover_the_same_twelve_instances(self):
        self.assertEqual(len(self.ids), 12)
        for split in ("note", "parity"):
            with self.subTest(split=split):
                self.assertEqual(set(self.adapter(split=split).task_ids), set(self.ids))
                self.assertEqual(len(self.adapter(split=split).task_ids), 12)

    def test_parity_selection_uses_its_manifest_list(self):
        subset = [self.ids[-1], self.ids[0]]
        with patch.dict(generation.SPLITS, {"parity": subset}):
            self.assertEqual(self.adapter(split="parity").task_ids, subset)
            self.assertEqual(self.adapter(split="note").task_ids, self.ids)

    def test_explicit_ids_must_belong_to_selected_split(self):
        subset = [self.ids[-1], self.ids[0]]
        with patch.dict(generation.SPLITS, {"parity": subset}):
            self.assertEqual(
                self.adapter(split="parity", task_ids=[self.ids[0]]).task_ids,
                [self.ids[0]],
            )
            with self.assertRaises(ValueError):
                self.adapter(split="parity", task_ids=[self.ids[1]])

    def test_invalid_split_and_task_ids_are_rejected(self):
        with self.assertRaises((ValueError, KeyError)):
            self.adapter(split="unknown")
        for task_ids in (["unknown-task"], [self.ids[0], self.ids[0]]):
            with self.subTest(task_ids=task_ids), self.assertRaises(ValueError):
                self.adapter(task_ids=task_ids)

    def test_limit_applies_after_split_and_explicit_selection(self):
        subset = [self.ids[-1], self.ids[0], self.ids[1]]
        with patch.dict(generation.SPLITS, {"parity": subset}):
            self.assertEqual(self.adapter(split="parity", limit=2).task_ids, subset[:2])
            explicit = list(reversed(subset))
            self.assertEqual(
                self.adapter(split="parity", task_ids=explicit, limit=1).task_ids,
                explicit[:1],
            )
        for limit in (0, -1):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                self.adapter(limit=limit)

    def test_default_cli_output_matches_harbor_config(self):
        with patch.object(sys, "argv", ["stressweb"]), patch.object(
            generation.StressWebAdapter, "run", autospec=True
        ) as run:
            main()
        self.assertEqual(run.call_args.args[0].output_dir, Path("datasets/stressweb"))

    def test_cli_forwards_split_before_run(self):
        subset = [self.ids[-1], self.ids[0]]
        with patch.dict(generation.SPLITS, {"parity": subset}):
            for split, expected in (("note", self.ids), ("parity", subset)):
                with self.subTest(split=split):
                    argv = [
                        "stressweb", "--output-dir", "unused-output",
                        "--cache-dir", "unused-cache", "--split", split,
                    ]
                    with patch.object(sys, "argv", argv), patch.object(
                        generation.StressWebAdapter, "run", autospec=True
                    ) as run:
                        main()
                    run.assert_called_once()
                    self.assertEqual(run.call_args.args[0].task_ids, expected)


if __name__ == "__main__":
    unittest.main()
