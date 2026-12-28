import json
import tempfile
import unittest
from pathlib import Path

from ppbench_adapter.adapter import PencilPuzzleBenchAdapter
from ppbench_adapter.check_task_set import check_task_set, task_directories

MANIFEST = Path(__file__).resolve().parents[1] / "parity_task_ids.json"


class TaskSetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dataset = Path(temp.name)
        self.parity = json.loads(MANIFEST.read_text(encoding="utf-8"))

    def test_full_to_parity(self):
        PencilPuzzleBenchAdapter(self.dataset).run()
        self.assertEqual(len(task_directories(self.dataset)), 300)
        with self.assertRaisesRegex(ValueError, "Task set mismatch"):
            check_task_set(self.dataset, self.parity)
        with self.assertRaisesRegex(ValueError, "--overwrite"):
            PencilPuzzleBenchAdapter(self.dataset, split="parity").run()
        self.assertEqual(len(task_directories(self.dataset)), 300)

        PencilPuzzleBenchAdapter(self.dataset, split="parity", overwrite=True).run()
        check_task_set(self.dataset, self.parity)
        self.assertEqual(len(list(self.dataset.iterdir())), 40)

    def test_subset_and_unrelated_files(self):
        notes = self.dataset / "notes"
        notes.write_text("keep")
        with self.assertRaisesRegex(ValueError, "--overwrite"):
            PencilPuzzleBenchAdapter(self.dataset, limit=1).run()
        PencilPuzzleBenchAdapter(
            self.dataset, task_ids=self.parity[:2], overwrite=True
        ).run()
        check_task_set(self.dataset, self.parity[:2])
        PencilPuzzleBenchAdapter(
            self.dataset, split="parity", limit=1, overwrite=True
        ).run()
        check_task_set(self.dataset, self.parity[:1])
        self.assertEqual(notes.read_text(), "keep")

    def test_unrelated_task_is_preserved(self):
        other = self.dataset / "other"
        other.mkdir()
        config = other / "task.toml"
        config.write_text('[task]\nname = "other/benchmark"\n')
        with self.assertRaisesRegex(ValueError, "unrelated"):
            PencilPuzzleBenchAdapter(self.dataset, limit=1, overwrite=True).run()
        self.assertTrue(config.exists())

    def test_duplicate_task_in_another_directory(self):
        for label in (self.parity[0].split("/")[-1], "duplicate"):
            path = self.dataset / label
            path.mkdir()
            (path / "task.toml").write_text(f'[task]\nname = "{self.parity[0]}"\n')
        with self.assertRaisesRegex(ValueError, "Task set mismatch"):
            check_task_set(self.dataset, self.parity[:1])
