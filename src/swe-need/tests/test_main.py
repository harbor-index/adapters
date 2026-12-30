"""CLI safety checks. All inputs and generated files are disposable fixtures."""

import io
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from swe_need import adapter, main


class MainTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.output = self.root / "tasks"
        self.a, self.b = sorted(adapter.release.pins())[:2]
        self.rows = self.enterContext(patch.object(adapter.release, "rows"))
        self.upstream = self.enterContext(patch.object(adapter.release, "upstream"))
        self.enterContext(patch.object(adapter, "Evaluator"))
        self.rows.return_value = {
            tag: {"repo": "sample/repo", "base_commit": "0" * 40} for tag in (self.a, self.b)
        }
        self.enterContext(patch.object(adapter, "prepare_base"))
        self.write = self.enterContext(patch.object(adapter.SweNeedAdapter, "_write"))
        self.enterContext(redirect_stderr(io.StringIO()))
        self.stdout = self.enterContext(redirect_stdout(io.StringIO()))

    def cli(self, *args):
        main.main(["--output-dir", str(self.output), *args])

    def reject(self, *args):
        with self.assertRaises(SystemExit) as error:
            self.cli(*args)
        self.assertEqual(error.exception.code, 2)
        self.rows.assert_not_called()
        self.upstream.assert_not_called()
        self.write.assert_not_called()

    def manifest(self):
        return (
            f'[task]\nname="swe-need/{self.a}"\n[metadata]\nsource_id="{self.a}"\n'
            f'dataset_revision="{adapter.release.DATASET_REV}"\n'
        )

    def test_default_destination_and_sorted_limit(self):
        with chdir(self.root):
            main.main(["--limit", "1"])
        output = self.root / "datasets/swe-need"
        self.assertEqual(list(output.iterdir()), [output / self.a])

    def test_explicit_order(self):
        self.cli("--task-ids", f"{self.b}, {self.a}")
        self.assertEqual(
            self.stdout.getvalue().splitlines(), [str(self.output / self.b), str(self.output / self.a)]
        )

    def test_validate_every_id_before_limit(self):
        for tail in (self.a, "../other", "", "unknown"):
            self.reject("--task-ids", self.a + "," + tail, "--limit", "1")
        self.reject("--limit", "0")

    def test_parity_list_is_exact(self):
        ids = self.root / "ids"
        args = ["--split", "parity", "--parity-ids", str(ids)]
        self.reject(*args)
        for invalid in ("", f"{self.a}\n{self.a}", f"{self.a},{self.b}"):
            ids.write_text(invalid)
            self.reject(*args)
        ids.write_text(f"{self.b}\n{self.a}\n")
        self.reject(*args, "--limit", "1")
        self.reject(*args, "--task-ids", self.a)
        self.reject("--parity-ids", str(ids))
        self.cli(*args)
        self.assertEqual(
            self.stdout.getvalue().splitlines(), [str(self.output / self.b), str(self.output / self.a)]
        )

    def test_default_parity_sample(self):
        tags = Path(main.__file__).with_name("parity.txt").read_text().splitlines()
        self.assertEqual(len(set(tags)), 10)
        self.rows.return_value = dict.fromkeys(tags, self.rows.return_value[self.a])
        self.cli("--split", "parity")
        self.assertEqual(self.stdout.getvalue().splitlines(), [str(self.output / tag) for tag in tags])

    def test_parity_does_not_populate_the_default_full_dataset(self):
        with chdir(self.root):
            ids = self.root / "ids"
            ids.write_text(self.a)
            main.main(["--split", "parity", "--parity-ids", str(ids)])
            self.assertTrue((Path("datasets/swe-need-parity") / self.a).is_dir())
            self.assertFalse(adapter.DEFAULT_OUTPUT.exists())
            main.main(["--task-ids", self.a])
            self.assertTrue((adapter.DEFAULT_OUTPUT / self.a).is_dir())

    def test_reject_nested_task_destination_and_inputs(self):
        self.output.mkdir()
        (self.output / "task.toml").touch()
        self.reject("--split", "parity")
        self.reject("--task-ids", self.a)
        self.reject("--limit", "1")
        (self.output / "task.toml").unlink()
        for flag in ("--cache-dir", "--parquet", "--upstream"):
            self.reject("--task-ids", self.a, flag, str(self.output / self.a / "keep"))
        folder = self.output / self.a
        folder.mkdir()
        (folder / "task.toml").write_text(self.manifest())
        ids = folder / "ids"
        ids.write_text(self.a)
        self.reject("--split", "parity", "--parity-ids", str(ids), "--overwrite")
        self.assertTrue(ids.is_file())

    def test_later_conflict_stops_before_first_write(self):
        (self.output / self.b).mkdir(parents=True)
        self.reject("--limit", "2")
        self.reject("--limit", "2", "--overwrite")

    def test_parity_rejects_existing_unselected_tasks_even_with_overwrite(self):
        ids = self.root / "ids"
        ids.write_text(self.a + "\n")
        other = self.output / self.b
        other.mkdir(parents=True)
        marker = other / "task.toml"
        marker.write_text(self.manifest().replace(self.a, self.b))
        args = ["--split", "parity", "--parity-ids", str(ids)]
        self.reject(*args)
        self.reject(*args, "--overwrite")
        self.assertEqual(marker.read_text(), self.manifest().replace(self.a, self.b))
        self.assertFalse((self.output / self.a).exists())

    def test_parity_allows_matching_tasks_and_unrelated_files(self):
        ids = self.root / "ids"
        ids.write_text(self.a + "\n")
        target = self.output / self.a
        target.mkdir(parents=True)
        (target / "task.toml").write_text(self.manifest())
        (self.output / "notes").mkdir()
        self.cli("--split", "parity", "--parity-ids", str(ids), "--overwrite")
        self.assertTrue((target / "instruction.md").is_file())
        self.assertTrue((self.output / "notes").is_dir())

    def test_output_and_task_links_including_dangling(self):
        for link in (self.output, self.output / self.a):
            link.parent.mkdir(exist_ok=True)
            for target in (self.root, self.root / "absent"):
                link.symlink_to(target, target_is_directory=True)
                self.reject("--limit", "1", "--overwrite")
                link.unlink()

    def test_only_matching_local_manifest_can_be_replaced(self):
        folder = self.output / self.a
        folder.mkdir(parents=True)
        marker = folder / "task.toml"
        outside = self.root / "unrelated"
        outside.write_text(self.manifest())
        marker.symlink_to(outside)
        self.reject("--limit", "1", "--overwrite")
        marker.unlink()
        for invalid in (
            "broken",
            'task="x"',
            self.manifest().replace(self.a, self.b),
            self.manifest().replace(adapter.release.DATASET_REV, "wrong"),
        ):
            marker.write_text(invalid)
            self.reject("--limit", "1", "--overwrite")
        marker.write_text(self.manifest())
        self.reject("--limit", "1")
        self.cli("--limit", "1", "--overwrite")
        self.assertTrue((folder / "instruction.md").is_file())
        self.assertEqual(outside.read_text(), self.manifest())

    def test_conflict_during_generation_preserves_new_destination(self):
        target = self.output / self.a
        self.write.side_effect = lambda *_: target.mkdir()
        with self.assertRaises(SystemExit):
            self.cli("--limit", "1")
        self.assertTrue(target.is_dir())
        self.assertEqual(list(target.iterdir()), [])

    def test_failed_generation_preserves_existing_files(self):
        folder = self.output / self.a
        folder.mkdir(parents=True)
        (folder / "task.toml").write_text(self.manifest())
        (folder / "original").write_text("retain")
        self.write.side_effect = OSError("failed conversion")
        with self.assertRaises(SystemExit):
            self.cli("--limit", "1", "--overwrite")
        self.assertEqual((folder / "original").read_text(), "retain")
        self.assertEqual(list(self.output.iterdir()), [folder])
