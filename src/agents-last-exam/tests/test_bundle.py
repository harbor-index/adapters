import hashlib
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

bundle = runpy.run_path(str(Path(__file__).parents[1] / "scripts/build_bundle.py"))


class BundleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_only_locked_wheels(self):
        good = self.root / "ok.whl"
        good.write_bytes(b"pinned wheel")
        (self.root / "unrelated.whl").write_bytes(b"unrelated")
        lock = f"ok==1 --hash=sha256:{hashlib.sha256(good.read_bytes()).hexdigest()}"
        self.assertEqual(bundle["runtime_wheels"](self.root, lock), [good])
        good.write_bytes(b"bad wheel")
        with self.assertRaisesRegex(ValueError, "mismatched"):
            bundle["runtime_wheels"](self.root, lock)

    def test_gated_task_cannot_be_bundled(self):
        (self.root / "tests").mkdir()
        (self.root / "tests/case.json").write_text('{"references":[]}')
        (self.root / "task.toml").write_text(
            '[metadata]\nale_task="engineering/kicad_navswitch_library_integration_release_002"'
        )
        with self.assertRaisesRegex(ValueError, "gated"):
            bundle["export_files"](self.root)

    def test_local_files_excluded(self):
        (self.root / "tests").mkdir()
        (self.root / "tests/case.json").write_text(json.dumps({"references": []}))
        (self.root / "task.toml").write_text(
            '[metadata]\nale_task="engineering/pcb_layout_kicad_1"\n[environment]\ndocker_image="vm"'
        )
        (self.root / ".env").touch()
        (self.root / "job.yaml").touch()
        (self.root / "tests/debug.log").touch()
        # Use a tiny local manifest in place of the public pin set.
        root = self.root / "adapter"
        source = root / "src/agents_last_exam/sources.json"
        source.parent.mkdir(parents=True)
        source.write_text(
            json.dumps(
                {
                    "common": {},
                    "tasks": {
                        "engineering/pcb_layout_kicad_1": {
                            "inputs": {},
                            "code": {},
                            "references": [],
                        }
                    },
                }
            )
        )
        for name in (
            "instruction.md",
            "environment/preflight.py",
            "environment/Dockerfile",
            "tests/verify.py",
            "tests/provenance.py",
            "tests/test.bat",
            "solution/solve.bat",
            "solution/build_mini_encabulator.py",
        ):
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.touch()
        with patch.dict(bundle["export_files"].__globals__, ROOT=root):
            paths = bundle["export_files"](self.root)
        self.assertIn(self.root / "solution/build_mini_encabulator.py", paths)
        self.assertIn(self.root / "tests/provenance.py", paths)
        self.assertFalse(
            {".env", "job.yaml", "debug.log"}.intersection(p.name for p in paths)
        )
