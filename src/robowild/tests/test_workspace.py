"""Check public workspace boundaries without a GPU or a model."""

from io import BytesIO
from pathlib import Path
import runpy
import sys
import tarfile
import tempfile
import unittest

from robowild.adapter import TEMPLATE

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from manual import public_workspace

ENV = TEMPLATE / "environment"
unpack = runpy.run_path(str(ENV / "install_workspace.py"))["unpack"]
resolve_tool = runpy.run_path(str(ENV / "claude_hook.py"))["resolve_tool"]


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        self.dest = self.root / "dest"
        self.archive = self.root / "public.tar.gz"
        for name in (
            "sdk/pyproject.toml",
            "sdk/src/robot_sdk/client.py",
            "dependencies/curobo/example.py",
            "robot/description.json",
            "robot/meshes/link.obj",
            ".harness/control",
            "report.json",
            ".venv/bin/python",
            "sdk/__pycache__/module.pyc",
        ):
            path = self.source / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(name)

    def test_only_public_trees(self):
        self.archive.write_bytes(public_workspace(self.source))
        unpack(self.archive, self.dest)
        self.assertEqual(
            {p.name for p in self.dest.iterdir()}, {"sdk", "dependencies", "robot"}
        )
        self.assertFalse((self.dest / "sdk/__pycache__").exists())
        for path in self.dest.rglob("*"):
            if path.is_file():
                self.assertEqual(path.read_text(), str(path.relative_to(self.dest)))
                self.assertEqual(path.stat().st_mode & 0o022, 0)

    def test_reject_link_and_escape(self):
        (self.source / "sdk/link").symlink_to(self.source / "report.json")
        with self.assertRaises(ValueError):
            public_workspace(self.source)
        for name in ("sdk/../private", "report.json", "/robot/private"):
            with tarfile.open(self.archive, "w:gz") as tar:
                tar.addfile(tarfile.TarInfo(name), BytesIO())
            with self.assertRaises(ValueError):
                unpack(self.archive, self.dest)

    def test_claude_paths(self):
        def check(tool, path):
            return resolve_tool(dict(tool_name=tool, tool_input=dict(file_path=path)))

        self.assertEqual(
            check("Read", "robot/link.obj")["updatedInput"]["file_path"],
            "/workspace/robot/link.obj",
        )
        for path in ("scratch/plan.py", "sdk/src/robot_sdk/actions.py"):
            self.assertEqual(check("Edit", path)["permissionDecision"], "allow")
        for path in ("dependencies/x", "robot/link.obj", "sdk/../TASK.md"):
            self.assertEqual(check("Write", path)["permissionDecision"], "deny")
        self.assertEqual(check("Read", "../etc/passwd")["permissionDecision"], "deny")
