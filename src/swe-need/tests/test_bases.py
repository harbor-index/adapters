"""Check source pinning, offline reuse, and archive safety without external calls."""

import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from swe_need import bases


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_cache_identity_and_integrity(self):
        src = self.root / "test"
        src.mkdir()
        bases._git(src, "init", "-q", "--template=")
        (src / "code").write_text("first")
        (src / "link").symlink_to("code")
        bases._git(src, "add", "code", "link")
        bases._git(src, "-c", "user.name=Test", "-c", "user.email=t@example.invalid", "commit", "-qm", "one")
        commit = bases._git(src, "rev-parse", "HEAD")
        (src / "code").write_text("changed")
        out = self.root / "bases" / "sample.tar.gz"
        out.parent.mkdir()
        bases._archive(src, "test/project", commit, out)
        with tarfile.open(out) as tar:
            self.assertEqual(set(tar.getnames()), {"code", "link"})
            self.assertEqual(tar.extractfile("code").read(), b"first")
        with patch.object(bases, "_git", side_effect=AssertionError("offline")):
            self.assertEqual(bases.prepare_base("test/project", commit, self.root, "sample"), out)
            with self.assertRaises(ValueError):
                bases.prepare_base("wrong/project", commit, self.root, "sample")
            out.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                bases.prepare_base("test/project", commit, self.root, "sample")

    def test_reject_unsafe_members(self):
        archive = self.root / "bad.tar.gz"
        for name, link in [
            ("../move", ""),
            ("/absolute", ""),
            (".git/config", ""),
            ("link", "/outside"),
            ("nested/link", "../../outside"),
        ]:
            with self.subTest(name=name, target=link):
                with tarfile.open(archive, "w:gz", pax_headers={"comment": "pin"}) as tar:
                    info = tarfile.TarInfo(name)
                    if link:
                        info.type, info.linkname = tarfile.SYMTYPE, link
                    tar.addfile(info, io.BytesIO())
                with self.assertRaises(ValueError):
                    bases._check_archive(archive, "pin")

    def test_bad_coordinates_rejected_before_io(self):
        with patch.object(bases, "_git", side_effect=AssertionError("offline")):
            for repo, rev, tag in [
                ("owner/name", "main", "task"),
                ("owner/name", "a" * 40, "../task"),
                ("../name", "a" * 40, "task"),
            ]:
                with self.assertRaises(ValueError):
                    bases.prepare_base(repo, rev, self.root, tag)

    def test_symlink_hops_before_parent_traversal(self):
        archive = self.root / "links.tar.gz"
        for target in ["base/file", "base/../escape", "chain"]:
            with tarfile.open(archive, "w:gz", pax_headers={"comment": "pin"}) as tar:
                for name, dest in [("dir/base", ".."), ("dir/chain", target)]:
                    info = tarfile.TarInfo(name)
                    info.type, info.linkname = tarfile.SYMTYPE, dest
                    tar.addfile(info)
            if target == "base/file":
                bases._check_archive(archive, "pin")
            else:
                with self.assertRaises(ValueError):
                    bases._check_archive(archive, "pin")
