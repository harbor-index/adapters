import asyncio
import os
import runpy
import subprocess
import sys
import tempfile
import tomllib
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from agents_last_exam.adapter import NAV, PCB, SOURCES, AgentsLastExamAdapter, fetch


class AdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / "tasks"

    def test_reject_bad_selection_before_download(self):
        with patch("agents_last_exam.adapter.urlopen") as request:
            for args in (
                {"task_ids": ["../unknown"]},
                {"limit": 0},
                {"task_ids": [PCB, PCB]},
            ):
                with self.subTest(args=args), self.assertRaises(ValueError):
                    AgentsLastExamAdapter(self.dest, **args).run()
            request.assert_not_called()

    def test_reference_is_required_before_download(self):
        with patch("agents_last_exam.adapter.urlopen") as request:
            with self.assertRaisesRegex(ValueError, "reference-dir"):
                AgentsLastExamAdapter(self.dest, task_ids=[NAV]).run()
            with self.assertRaisesRegex(ValueError, "Missing verifier file"):
                AgentsLastExamAdapter(
                    self.dest, task_ids=[NAV], reference_dir=self.root
                ).run()
            request.assert_not_called()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_checksum_mismatch_does_not_write_file(self):
        with patch(
            "agents_last_exam.adapter.urlopen", return_value=BytesIO(b"unexpected")
        ):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                fetch("https://example.invalid", {"main.py": "0" * 64}, self.dest)
        self.assertFalse((self.dest / "main.py").exists())

    def test_powershell_fallback_for_renamed_board(self):
        verifier = (
            Path(__file__).parents[1]
            / "src/agents_last_exam/task-template/tests/verify.py"
        )
        session = runpy.run_path(str(verifier))["GuestSession"]()
        script = "Get-ChildItem -Filter *.kicad_pcb | Select-Object -First 1"
        with patch("subprocess.run") as run:
            asyncio.run(
                session.run_command(f"powershell -NoProfile -Command '{script}'")
            )
        self.assertEqual(
            run.call_args.args[0], ["powershell", "-NoProfile", "-Command", script]
        )

    def test_overwrite_protects_unrelated_directory(self):
        existing = self.dest / "ale-engineering-pcb-layout-kicad-1"
        existing.mkdir(parents=True)
        (existing / "task.toml").write_text('version = "1.0"')
        with self.assertRaisesRegex(ValueError, "Not an export"):
            AgentsLastExamAdapter(self.dest, overwrite=True).run()
        self.assertTrue((existing / "task.toml").is_file())

    @unittest.skipUnless(os.getenv("ALE_PUBLIC_TESTS"), "downloads public ALE files")
    def test_private_solution_replay_layout(self):
        supplied = self.root / "replay" / PCB / "base/output"
        supplied.mkdir(parents=True)
        (supplied / "sample.kicad_pcb").write_text("layout test only")
        (task,) = AgentsLastExamAdapter(
            self.dest, oracle_dir=self.root / "replay", container_base="local/kicad:10"
        ).run()
        self.assertIn(
            "FROM local/kicad:10", (task / "environment/Dockerfile").read_text()
        )
        config = tomllib.loads((task / "task.toml").read_text())
        self.assertNotIn("docker_image", config["environment"])
        self.assertTrue((task / "solution/output/sample.kicad_pcb").exists())
        self.assertIn("base\\output", (task / "solution/solve.bat").read_text())
        self.assertFalse(list((task / "environment").rglob("sample.kicad_pcb")))

    @unittest.skipUnless(os.getenv("ALE_PUBLIC_TESTS"), "downloads public ALE files")
    def test_public_pcb(self):
        (task,) = AgentsLastExamAdapter(self.dest, limit=1).run()
        config = tomllib.loads((task / "task.toml").read_text())
        self.assertEqual(
            config["task"]["name"], "rdi-berkeley/ale-engineering-pcb-layout-kicad-1"
        )
        self.assertEqual(config["environment"]["os"], "windows")
        self.assertEqual(config["agent"]["timeout_sec"], 7200)
        self.assertFalse(list(task.rglob("*.pyc")))
        self.assertFalse((task / "solution").exists())
        self.assertTrue(
            (task / "environment/input/mini_encabulator.kicad_sch").is_file()
        )
        self.assertIn(
            "mini_encabulator.kicad_pcb", (task / "instruction.md").read_text()
        )
        self.assertFalse((task / "environment/Dockerfile").exists())
        with self.assertRaises(FileExistsError):
            AgentsLastExamAdapter(self.dest).run()

    @unittest.skipUnless(os.getenv("ALE_PUBLIC_TESTS"), "downloads public ALE files")
    def test_navswitch_staging_only(self):
        # Dummy files exercise the boundary, NOT grading or oracle correctness.
        refs = self.root / "references"
        for file in SOURCES["tasks"][NAV]["references"]:
            target = refs / file
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("staging-marker")
        (task,) = AgentsLastExamAdapter(
            self.dest, task_ids=[NAV], reference_dir=refs
        ).run()
        self.assertTrue((task / "tests/reference/gold_project").is_dir())
        self.assertFalse((task / "environment/reference").exists())
        self.assertFalse((task / "solution").exists())
        self.assertIn("library-qualified name", (task / "instruction.md").read_text())
        for file in (task / "environment").rglob("*"):
            if file.is_file():
                self.assertNotIn(b"staging-marker", file.read_bytes())
        (task / "tests/reference/expected_outputs/drc.json").unlink()
        failed = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "verify.py"],
            cwd=task / "tests",
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("Missing ALE verifier input", failed.stderr)


if __name__ == "__main__":
    unittest.main()
