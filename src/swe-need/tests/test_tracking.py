"""Exercise the Dockerfile's base index and the real collection command without Docker."""

import os
import shlex
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from swe_need.adapter import TEMPLATE


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.base = self.root / "mnt/wt"
        self.src = self.root / "src"
        for path in [self.base, self.src, self.root / "tmp", self.root / "opt", self.root / "submission"]:
            path.mkdir(parents=True)
        self.env = dict(
            PATH=os.environ["PATH"],
            HOME=str(self.root),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
        )

    def run_local(self, script):
        for directory in ("mnt/wt", "src", "tmp", "opt", "submission"):
            script = script.replace("/" + directory, "@ROOT@/" + directory)
        script = script.replace("@ROOT@", shlex.quote(str(self.root)))
        subprocess.run(["sh", "-ec", script], cwd=self.src, env=self.env, check=True)

    def seed(self):
        # Start immediately after sync, using only synthetic files.
        script = (TEMPLATE / "environment/Dockerfile").read_text().split("shell -c true;", 1)[1]
        self.run_local(script)

    def collect(self):
        config = tomllib.loads((TEMPLATE / "task.toml").read_text())
        self.run_local(config["verifier"]["collect"][0]["command"])
        return (self.root / "submission/agent.patch").read_text()

    def test_ignored_source_is_tracked_without_adding_installed_dependencies(self):
        for directory in (self.base, self.src):
            (directory / ".gitignore").write_text("*.generated\nnode_modules/\n")
            (directory / "file [1].generated").write_text("baseline\n")
            (directory / "link.generated").symlink_to("file [1].generated")
        (self.src / "node_modules").mkdir()
        (self.src / "node_modules/installed").write_text("dependency\n")
        self.seed()
        self.assertEqual(self.collect(), "")
        (self.src / "file [1].generated").write_text("changed\n")
        (self.src / "link.generated").unlink()
        (self.src / "node_modules/installed").write_text("local change\n")
        diff = self.collect()
        self.assertIn("+changed", diff)
        self.assertIn("link.generated", diff)
        self.assertNotIn("installed", diff)

    def test_skipped_fixture_is_restored_from_archive(self):
        rel = Path("tests/fixture/node_modules/example/index.js")
        (self.base / rel).parent.mkdir(parents=True)
        (self.base / rel).write_text("fixture\n")
        for directory in (self.base, self.src):
            (directory / ".gitignore").write_text("node_modules/\n")
        self.seed()
        self.assertEqual((self.src / rel).read_text(), "fixture\n")
        self.assertEqual(self.collect(), "")
        (self.src / rel).write_text("updated\n")
        self.assertIn("+updated", self.collect())
