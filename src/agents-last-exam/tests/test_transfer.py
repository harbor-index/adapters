"""Transfer tests: a simulated CUA endpoint, real archives, no VM required."""

import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import stat
import tarfile
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agents_last_exam.runtime.guest import pack

HAS_RUNTIME = find_spec("httpx") is not None and find_spec("tenacity") is not None
if HAS_RUNTIME:
    import httpx

    from agents_last_exam.runtime.vm import collect, cua, files


class PackingTests(unittest.TestCase):
    def test_links_and_directory_errors_are_reported_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "guest"
            folder.mkdir()
            (root / "private").write_text("not an artifact")
            (folder / "link").symlink_to(root / "private")
            (folder / "subdir").symlink_to(root, target_is_directory=True)
            (folder / "unreadable").mkdir()
            (folder / "good").write_bytes(b"abc")
            archive, report = root / "out.tar.gz", root / "report.json"
            scandir = os.scandir

            def read_directory(path):
                if Path(path).name == "unreadable":
                    raise PermissionError(13, "denied", str(path))
                return scandir(path)

            with patch.object(os, "scandir", side_effect=read_directory):
                self.assertEqual(pack.pack(folder, archive, report), 0)
            with tarfile.open(archive) as result:
                self.assertEqual(result.getnames(), ["good"])
            meta = json.loads(report.read_text())
            self.assertEqual(
                {entry["path"] for entry in meta["skipped"]},
                {"link", "subdir", "unreadable"},
            )

    def test_windows_reparse_point_without_symlink_mode_is_rejected(self):
        info = SimpleNamespace(
            st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
        with (
            patch.object(os, "lstat", return_value=info),
            self.assertRaisesRegex(OSError, "reparse"),
        ):
            pack._plain_stat("junction")


@unittest.skipUnless(HAS_RUNTIME, "requires the runtime dependencies")
class TransferTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.client = AsyncMock()
        self.client.powershell.return_value = cua.ExecResult(0)
        self.files = files.VmFiles(self.client)
        self.jobs = AsyncMock()
        self.collector = collect.Collector(
            self.client, self.files, self.jobs, logging.getLogger()
        )
        self.addCleanup(self.collector.close)

    async def test_lost_append_reply_restarts_stream_at_zero(self):
        remote = bytearray()
        appends = []

        def handle(request):
            params = json.loads(request.content)["params"]
            appends.append(params["append"])
            if not params["append"]:
                remote.clear()
            remote.extend(base64.b64decode(params["content_b64"]))
            if len(appends) == 2:
                raise httpx.ReadTimeout("lost reply after write")
            return httpx.Response(200, json={"success": True})

        client = cua.CuaServerClient(
            "http://example.invalid", transport=httpx.MockTransport(handle)
        )
        self.addAsyncCleanup(client.close)
        data = b"12ab3"
        with patch.object(cua, "CHUNK_SIZE", 2), patch.object(asyncio, "sleep"):
            entry = await client.write_stream("file", io.BytesIO(data))
        self.assertEqual(appends, [False, True, False, True, True])
        self.assertEqual(remote, data)
        self.assertEqual(entry, (hashlib.sha256(data).hexdigest(), len(data)))
        await client.write_bytes("file", b"")
        self.assertEqual(remote, b"")

    async def test_verifier_upload_preserves_empty_dirs_and_checks_manifest(self):
        (self.root / "empty").mkdir()
        (self.root / "file").write_bytes(b"abc")
        self.client.write_stream.return_value = ("expected", 3)
        with (
            patch.object(self.files, "mkdirs") as mkdirs,
            patch.object(self.files, "manifest", return_value={"file": ("other", 3)}),
            self.assertRaisesRegex(RuntimeError, "failed verification"),
        ):
            await self.files.upload_dir(self.root, "C:/results")
        mkdirs.assert_awaited_once_with([r"C:\results", r"C:\results\empty"])

    async def test_cap_response_and_check_read_bounds(self):
        def receive(_):
            return httpx.Response(200, json={"success": True, "content_b64": "YWJj"})

        client = cua.CuaServerClient(
            "http://example.invalid", transport=httpx.MockTransport(receive)
        )
        self.addAsyncCleanup(client.close)
        with (
            patch.object(cua, "_MAX_RESPONSE", 8),
            self.assertRaisesRegex(RuntimeError, "exceeds"),
        ):
            await client.read_bytes("item", offset=0, length=3)
        with self.assertRaisesRegex(RuntimeError, "more than"):
            await client.read_bytes("item", offset=0, length=2)
        self.client.read_bytes.side_effect = [b"a", b"bc"]
        self.assertEqual(await files.read_range(self.client, "item", 0, 3), b"abc")

    async def test_untrusted_sizes_fail_before_allocation_or_reads(self):
        self.client.get_file_size.return_value = files._MAX_SMALL_READ + 1
        with self.assertRaisesRegex(ValueError, "small file size"):
            await self.files.read_small("report")
        for size in (-1, collect._MAX_TRANSFER + 1):
            with self.assertRaisesRegex(ValueError, "transfer size"):
                await self.collector._fetch("remote", size, "", self.root / "target")
        self.assertFalse(list(self.root.iterdir()))
        self.client.read_bytes.assert_not_called()

    async def test_fixed_worker_count_and_resume_only_missing_ranges(self):
        data = bytes(range(120))
        digest = hashlib.sha256(data).hexdigest()
        output = self.root / "file"
        workers = set()
        seen = set()

        async def read(_remote, offset, length):
            workers.add(asyncio.current_task())
            await asyncio.sleep(0)
            if offset == 20 and offset not in seen:
                seen.add(offset)
                raise RuntimeError("interrupted")
            self.assertNotIn(offset, seen - {20})
            seen.add(offset)
            return data[offset : offset + length]

        with (
            patch.object(self.collector, "_retrying", read),
            patch.object(self.collector, "_range_size", return_value=1),
        ):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                await self.collector._fetch("remote", len(data), digest, output)
            self.assertFalse(list(self.root.iterdir()))
            self.assertLessEqual(len(workers), collect._PARALLEL)
            workers.clear()
            await self.collector._fetch("remote", len(data), digest, output)
        self.assertLessEqual(len(workers), collect._PARALLEL)
        self.assertEqual(output.read_bytes(), data)
        self.assertEqual(list(self.root.iterdir()), [output])

    async def test_close_discards_incomplete_download(self):
        with (
            patch.object(
                self.collector, "_retrying", side_effect=RuntimeError("offline")
            ),
            self.assertRaisesRegex(RuntimeError, "offline"),
        ):
            await self.collector._fetch("remote", 2, "sha", self.root / "file")
        partial = self.collector._pending["remote"].path
        self.assertTrue(partial.is_file())
        self.assertFalse(list(self.root.iterdir()))
        self.collector.close()
        self.assertFalse(partial.parent.exists())

    async def test_root_path_not_interpolated_and_incomplete_pack_not_published(self):
        self.jobs.run.return_value = cua.ExecResult(0)
        report = {"skipped": [{"path": "locked", "error": "permission"}]}
        with (
            patch.object(
                self.files, "read_small", return_value=json.dumps(report).encode()
            ),
            self.assertRaisesRegex(RuntimeError, "incomplete collection.*locked"),
        ):
            await self.collector.directory("C:/", self.root / "output")
        call = self.jobs.run.await_args
        self.assertNotIn("--source", call.args[0])
        self.assertEqual(call.kwargs["env"]["HARBOR_PACK_SOURCE"], "C:\\")
        self.assertFalse((self.root / "output").exists())

    def test_unpack_limits_and_rejected_links_publish_nothing(self):
        archive, destination = self.root / "out.tar.gz", self.root / "submission"
        meta = {"files": 2, "bytes": 6}
        with tarfile.open(archive, "w:gz") as tar:
            for name in ("a", "b"):
                member = tarfile.TarInfo(name)
                member.size = 3
                tar.addfile(member, io.BytesIO(b"abc"))
        for setting, limit in (("_MAX_MEMBERS", 1), ("_MAX_EXPANDED", 5)):
            with (
                patch.object(collect, setting, limit),
                self.assertRaisesRegex(ValueError, "limits"),
            ):
                collect._unpack(archive, destination, meta)
            self.assertFalse(destination.exists())
        with self.assertRaisesRegex(ValueError, "report"):
            collect._unpack(archive, destination, {"files": 1, "bytes": 6})
        with tarfile.open(archive, "w:gz") as tar:
            link = tarfile.TarInfo("link")
            link.type = tarfile.SYMTYPE
            link.linkname = "other"
            tar.addfile(link)
        with self.assertRaisesRegex(ValueError, "only files"):
            collect._unpack(archive, destination, meta)
        self.assertFalse(destination.exists())

    def test_reject_directory_escape_and_windows_collisions(self):
        archive = self.root / "out.tar.gz"
        for bad in ("../file", "C:/file", "Dir/file", r"dir\file"):
            with self.subTest(bad=bad):
                with tarfile.open(archive, "w:gz") as tar:
                    tar.addfile(tarfile.TarInfo("dir/file"))
                    tar.addfile(tarfile.TarInfo(bad))
                with self.assertRaisesRegex(ValueError, "artifact path"):
                    collect._unpack(
                        archive, self.root / "target", {"files": 2, "bytes": 0}
                    )
                self.assertFalse((self.root / "target").exists())
