import hashlib
import os
import tarfile
import tempfile
import tomllib
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from agents_last_exam.adapter import SOURCES, AgentsLastExamAdapter, fetch

PCB = "engineering/pcb_layout_kicad_1"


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
                {
                    "task_ids": [
                        "engineering/kicad_navswitch_library_integration_release_002"
                    ]
                },
                {"task_ids": []},
                {"limit": 0},
                {"task_ids": [PCB, PCB]},
            ):
                with self.subTest(args=args), self.assertRaises(ValueError):
                    AgentsLastExamAdapter(self.dest, **args).run()
            request.assert_not_called()

    def test_checksum_mismatch_does_not_write_file(self):
        with (
            patch(
                "agents_last_exam.adapter.urlopen", return_value=BytesIO(b"unexpected")
            ),
            self.assertRaisesRegex(ValueError, "SHA-256"),
        ):
            fetch("https://example.invalid", {"main.py": "0" * 64}, self.dest)
        self.assertFalse((self.dest / "main.py").exists())

    def test_raw_outage_uses_one_pinned_archive_and_checks_each_file(self):
        from agents_last_exam.adapter import CODE, _code_archive, _public_file

        for fn in (_code_archive, _public_file):
            fn.cache_clear()
            self.addCleanup(fn.cache_clear)

        stream = BytesIO()
        prefix = f"agents-last-exam-{SOURCES['revision']}/tasks/"
        data = b"trusted bytes"
        with tarfile.open(fileobj=stream, mode="w:gz") as archive:
            for name in ("common_config.py", "common_setup.py", "not-requested"):
                info = tarfile.TarInfo(prefix + name)
                info.size = len(data)
                archive.addfile(info, BytesIO(data))
        stream.seek(0)
        error = HTTPError(CODE, 503, "unavailable", {}, None)
        with patch(
            "agents_last_exam.adapter.urlopen", side_effect=[error, stream, error]
        ) as request:
            fetch(
                CODE, {"common_config.py": hashlib.sha256(data).hexdigest()}, self.dest
            )
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                fetch(CODE, {"common_setup.py": "0" * 64}, self.dest)
        self.assertIn(SOURCES["revision"], request.call_args_list[1].args[0])
        self.assertNotIn("not-requested", _code_archive())
        self.assertEqual((self.dest / "common_config.py").read_bytes(), data)
        self.assertFalse((self.dest / "common_setup.py").exists())

    def test_reject_bad_oracle_before_download(self):
        with patch("agents_last_exam.adapter.urlopen") as request:
            with self.assertRaisesRegex(ValueError, "independently prepared"):
                AgentsLastExamAdapter(self.dest, oracle_dir=self.root).run()
            request.assert_not_called()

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
        (supplied / "mini_encabulator.kicad_pcb").write_text("layout test only")
        (supplied / ".env").write_text("not a solution")
        (task,) = AgentsLastExamAdapter(
            self.dest, oracle_dir=self.root / "replay", container_base="local/kicad:10"
        ).run()
        self.assertIn(
            "FROM local/kicad:10", (task / "environment/Dockerfile").read_text()
        )
        config = tomllib.loads((task / "task.toml").read_text())
        self.assertNotIn("docker_image", config["environment"])
        self.assertEqual(
            [p.name for p in (task / "solution/output").iterdir()],
            ["mini_encabulator.kicad_pcb"],
        )
        self.assertIn("base\\output", (task / "solution/solve.bat").read_text())
        self.assertFalse(list((task / "environment").rglob("*.kicad_pcb")))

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
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        self.assertEqual(
            config["verifier"]["env"]["ALE_REQUIRED_ARTIFACT"],
            config["artifacts"][0]["source"],
        )
        self.assertTrue((task / "solution/solve.bat").is_file())
        self.assertTrue((task / "solution/build_mini_encabulator.py").is_file())
        self.assertTrue(
            (task / "environment/input/mini_encabulator.kicad_sch").is_file()
        )
        self.assertIn(
            "mini_encabulator.kicad_pcb", (task / "instruction.md").read_text()
        )
        self.assertIn("COPY input/", (task / "environment/Dockerfile").read_text())
        with self.assertRaises(FileExistsError):
            AgentsLastExamAdapter(self.dest).run()


if __name__ == "__main__":
    unittest.main()
