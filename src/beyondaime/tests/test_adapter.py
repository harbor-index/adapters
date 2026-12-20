"""Offline checks with synthetic problems. No agent, Docker, or model is needed."""

import hashlib
import os
import runpy
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq
from beyondaime.main import main

from beyondaime import adapter


class AdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "tasks"
        self.source = self.root / "test.parquet"
        self.problems = [rf"Problem {i}. Find \(x^{{2}}\) for α." for i in range(100)]
        pq.write_table(
            pa.table({"problem": self.problems, "answer": range(9001, 9101)}),
            self.source,
        )
        digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.enterContext(patch.object(adapter, "SHA256", digest))

    def generate(self, **kwargs):
        return adapter.BeyondAIMEAdapter(
            self.output, source=self.source, **kwargs
        ).run()

    def test_all_rows_and_private_answers(self):
        self.assertEqual(self.generate(), (100, 0))
        self.assertEqual(len(list(self.output.iterdir())), 100)
        for i, problem in enumerate(self.problems):
            name = f"beyondaime-{i + 1:03d}"
            task = self.output / name
            config = tomllib.loads((task / "task.toml").read_text())
            self.assertEqual(config["task"]["name"], f"bytedance-seed/{name}")
            self.assertEqual(config["task"]["authors"], [{"name": "ByteDance-Seed"}])
            self.assertEqual(config["artifacts"], ["/app/answer.txt"])
            self.assertEqual(config["verifier"]["environment_mode"], "separate")
            self.assertEqual(config["environment"]["network_mode"], "public")
            self.assertEqual(config["agent"]["network_mode"], "no-network")
            self.assertEqual(config["verifier"]["network_mode"], "no-network")
            self.assertEqual(
                config["verifier"]["environment"]["network_mode"], "no-network"
            )
            for key in ("build_timeout_sec", "cpus", "memory_mb", "storage_mb", "gpus"):
                self.assertEqual(
                    config["verifier"]["environment"][key], config["environment"][key]
                )
            self.assertEqual(config["agent"]["user"], "solver")
            prompt = (task / "instruction.md").read_text()
            self.assertTrue(prompt.startswith(problem + "\n\n"))
            self.assertIn("/app/answer.txt", prompt)
            self.assertIn("ASCII digits only, with no commas, LaTeX", prompt)
            self.assertEqual(
                [p.name for p in (task / "environment").iterdir()], ["Dockerfile"]
            )
            answer = str(9001 + i)
            for filename in ("task.toml", "instruction.md", "environment/Dockerfile"):
                self.assertNotIn(answer, (task / filename).read_text())
            for filename in ("solution/solve.sh", "tests/test.sh"):
                self.assertIn(answer, (task / filename).read_text())
                self.assertTrue(os.access(task / filename, os.X_OK))

    def test_cli_filters_before_limit_and_keeps_original_ids(self):
        args = [
            "beyondaime",
            "--source",
            str(self.source),
            "--output-dir",
            str(self.output),
            "--task-ids",
            "beyondaime-100",
            "beyondaime-042",
            "--limit",
            "1",
        ]
        with patch.object(sys, "argv", args):
            main()
        self.assertEqual([p.name for p in self.output.iterdir()], ["beyondaime-042"])
        self.assertIn(
            self.problems[41],
            (self.output / "beyondaime-042/instruction.md").read_text(),
        )

    def test_overwrite_is_scoped_and_deterministic(self):
        self.assertEqual(self.generate(limit=2), (2, 0))
        first = self.output / "beyondaime-001/instruction.md"
        second = self.output / "beyondaime-002/instruction.md"
        expected = first.read_bytes()
        first.write_text("edited")
        second.write_text("unrelated")
        with self.assertRaisesRegex(ValueError, "--overwrite"):
            self.generate(limit=2)
        self.assertEqual(first.read_text(), "edited")
        self.assertEqual(
            self.generate(task_ids=["beyondaime-001"], overwrite=True), (1, 0)
        )
        self.assertEqual(first.read_bytes(), expected)
        self.assertEqual(second.read_text(), "unrelated")

    def test_selection_is_transactional(self):
        self.generate(limit=2)
        first, second, third = [
            self.output / n
            for n in ["beyondaime-001", "beyondaime-002", "beyondaime-003"]
        ]
        # A failed installation or a stale second target must leave the first untouched.
        original = second / "instruction.md"
        original.write_bytes(b"x" * original.stat().st_size)
        with self.assertRaisesRegex(ValueError, "--overwrite"):
            self.generate(limit=3)
        self.assertFalse(third.exists())
        self.assertEqual(original.read_bytes()[:1], b"x")
        (first / "instruction.md").write_text("keep this edit")
        rename = Path.rename

        def fail_install(path, target):
            if target == second and not path.parent.name.startswith(".previous-"):
                raise OSError("injected install failure")
            return rename(path, target)

        with (
            patch.object(Path, "rename", fail_install),
            self.assertRaisesRegex(OSError, "install failure"),
        ):
            self.generate(limit=3, overwrite=True)
        self.assertEqual((first / "instruction.md").read_text(), "keep this edit")
        self.assertEqual(original.read_bytes()[:1], b"x")
        self.assertEqual(set(self.output.iterdir()), {first, second})

    def test_overwrite_rejects_malformed_task_table(self):
        target = self.output / "beyondaime-001"
        target.mkdir(parents=True)
        config = target / "task.toml"
        for value in ('task = "not a table"', "task = []", "title = 1"):
            with self.subTest(value=value):
                config.write_text(value)
                with self.assertRaisesRegex(ValueError, "different task"):
                    self.generate(limit=1, overwrite=True)
                self.assertEqual(config.read_text(), value)

    def test_incomplete_or_unrelated_directories(self):
        target = self.output / "beyondaime-001"
        target.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "differs"):
            self.generate(limit=1)
        with self.assertRaisesRegex(ValueError, "non-task"):
            self.generate(limit=1, overwrite=True)
        (target / "task.toml").write_text('[task]\nname = "other/project"\n')
        with self.assertRaisesRegex(ValueError, "different task"):
            self.generate(limit=1, overwrite=True)
        target.rename(self.output / "other")
        with self.assertRaisesRegex(ValueError, "Unexpected task"):
            self.generate(overwrite=True)
        self.assertFalse(target.exists())
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.generate(task_ids=[target.name, target.name])

    def test_reuse_requires_identical_files_and_modes(self):
        self.generate(limit=1)
        self.assertEqual(self.generate(limit=1), (0, 1))
        task = self.output / "beyondaime-001"
        script = task / "tests/test.sh"
        script.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "differs"):
            self.generate(limit=1)
        script.chmod(0o755)
        extra = task / "environment/unexpected.txt"
        extra.write_text("stale input")
        with self.assertRaisesRegex(ValueError, "differs"):
            self.generate(limit=1)
        self.assertEqual(self.generate(limit=1, overwrite=True), (1, 0))
        self.assertFalse(extra.exists())
        # A link to identical bytes is still a different task.
        saved = script.rename(self.root / "saved")
        script.symlink_to(saved)
        with self.assertRaisesRegex(ValueError, "differs"):
            self.generate(limit=1)

    def test_cli_default_output(self):
        args = ["beyondaime", "--source", str(self.source), "--limit", "1"]
        with chdir(self.root), patch.object(sys, "argv", args):
            main()
        task = self.root / "datasets/beyondaime/beyondaime-001"
        self.assertTrue((task / "task.toml").is_file())

    def test_invalid_selection_writes_nothing(self):
        with self.assertRaisesRegex(ValueError, "Unknown task IDs"):
            self.generate(task_ids=["beyondaime-001", "../elsewhere"])
        with self.assertRaisesRegex(ValueError, "positive"):
            self.generate(limit=0)
        self.assertFalse(self.output.exists())

    def test_rejects_changed_source_before_parsing(self):
        self.source.write_bytes(b"corrupted")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.generate()
        self.assertFalse(self.output.exists())

    def test_refuses_to_replace_symlink(self):
        self.output.mkdir()
        (self.output / "beyondaime-001").symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "task directory"):
            self.generate(limit=1, overwrite=True)
        self.assertTrue(self.source.exists())

    def test_verifier_writes_reward_and_exit_status(self):
        self.generate(limit=1)
        checks = self.output / "beyondaime-001/tests"
        # Redirect the fixed container paths to an isolated temporary directory.
        script = (checks / "test.sh").read_text()
        script = script.replace("/usr/local/bin/python3", '"' + sys.executable + '"')
        script = script.replace(
            "/tests/verify.py", '"' + str(checks / "verify.py") + '"'
        )
        script = script.replace("/app/answer.txt", "answer.txt").replace(
            "/logs/verifier", "verifier"
        )
        for value, reward in ((None, 0), ("", 0), ("9002", 0), ("9001\n", 1)):
            with self.subTest(value=value):
                if value is not None:
                    (self.root / "answer.txt").write_text(value)
                reward_file = self.root / "verifier/reward.txt"
                reward_file.unlink(missing_ok=True)
                result = subprocess.run(
                    ["bash", "-c", script], check=False, cwd=self.root
                )
                self.assertEqual(result.returncode, 1 - reward)
                self.assertEqual(reward_file.read_text(), f"{reward}\n")

        # A broken checker must surface as an infrastructure error, even when Python exits 1.
        reward_file.write_text("1")
        json_reward = reward_file.with_suffix(".json")
        json_reward.write_text('{"reward": 1}')
        (checks / "verify.py").write_text("raise RuntimeError('broken grader')")
        result = subprocess.run(
            ["bash", "-c", script], cwd=self.root, capture_output=True, check=False
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"broken grader", result.stderr)
        self.assertFalse(reward_file.exists())
        self.assertFalse(json_reward.exists())


class VerifierTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "answer.txt"
        self.matches = runpy.run_path(str(adapter.TEMPLATE / "tests/verify.py"))[
            "matches"
        ]

    def test_unexpected_io_error_propagates(self):
        with (
            patch("os.open", side_effect=OSError("storage unavailable")),
            self.assertRaisesRegex(OSError, "storage unavailable"),
        ):
            self.matches(self.file, 7)

    def test_integer_equality(self):
        for data in (b"33124147", b"\t 0033124147\r\n"):
            self.file.write_bytes(data)
            self.assertTrue(self.matches(self.file, 33124147))
        self.file.write_bytes(b"33,124,147")
        self.assertFalse(self.matches(self.file, 33124147))

    def test_malformed_answers(self):
        for data in (
            b"",
            b"  ",
            b"0",
            b"7.0",
            b"7 7",
            b"7\n8",
            b"-7",
            b"7_0",
            b"7e0",
            b"answer: 7",
            rb"\boxed{7}",
            b"\xff7",
            b"0" * 4096 + b"7",
            "٧".encode(),
        ):
            with self.subTest(data=data[:24]):
                self.file.write_bytes(data)
                self.assertFalse(self.matches(self.file, 7))

    def test_missing_nonregular_and_symlink(self):
        self.assertFalse(self.matches(self.file, 7))
        self.assertFalse(self.matches(self.file.parent, 7))
        target = self.file.with_name("other")
        target.write_text("7")
        self.file.symlink_to(target)
        self.assertFalse(self.matches(self.file, 7))
        self.file.unlink()
        os.mkfifo(self.file)
        self.assertFalse(self.matches(self.file, 7))
