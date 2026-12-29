"""Check the verifier's actual Python startup and import search order."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from os_omni.adapter import TEMPLATE


class VerifierImportTests(unittest.TestCase):
    def test_agent_directories_are_excluded(self):
        tests = TEMPLATE / "tests"
        launch = (tests / "test.sh").read_text().splitlines()[-1]
        self.assertEqual(launch, "exec /usr/local/bin/python -I /tests/verifier.py")
        # Exercise the real path setup before the first third-party import.
        setup, marker, _ = (tests / "verifier.py").read_text().partition("import yaml")
        self.assertTrue(marker)
        probe = """
import importlib.util
import json
print(json.dumps([sys.path, importlib.util.find_spec("agent_probe") is None]))
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            user_site = (
                root
                / "lib"
                / f"python{sys.version_info.major}.{sys.version_info.minor}"
                / "site-packages"
            )
            for folder in (root, root / "pythonpath", user_site):
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "agent_probe.py").touch()
            output = subprocess.check_output(
                [sys.executable, "-I", "-c", setup + probe],
                cwd=root,
                env=dict(
                    os.environ,
                    PYTHONPATH=str(root / "pythonpath"),
                    PYTHONUSERBASE=str(root),
                ),
                text=True,
            )
        paths, excluded = json.loads(output)
        self.assertTrue(excluded)
        self.assertEqual(paths[:3], ["/tests", "/opt/os-omni-adapter", "/opt/os-omni"])
        baseline = subprocess.check_output(
            [
                sys.executable,
                "-I",
                "-c",
                "import json,sys; print(json.dumps(sys.path))",
            ],
            text=True,
        )
        self.assertEqual(paths[3:], json.loads(baseline))
