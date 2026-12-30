"""Offline source-loader tests. No benchmark questions, patches or test cases."""

import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyarrow as pa
import pyarrow.parquet as pq

from swe_need import release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache = self.root / "cache"
        self.network = self.enterContext(patch.object(release, "urlopen"))
        self.network.side_effect = AssertionError("unexpected download")

    def test_lock_identity_and_allowed_fields(self):
        images = release.pins()
        self.assertEqual(len(images), 101)
        self.assertEqual(len({p["digest"] for p in images.values()}), 99)
        self.assertEqual(images["valibot802v"]["profile"]["workdir"], "/src/library")
        for tag, pin in images.items():
            self.assertEqual(set(pin), {"tag", "repo", "digest", "profile"})
            self.assertEqual(pin["tag"], tag)
            self.assertRegex(pin["digest"], r"^sha256:[0-9a-f]{64}$")
            self.assertEqual(set(pin["profile"]), {"workdir", "adapter", "test"})

    def test_local_parquet_and_identity_checks(self):
        rows = [
            {"instance_id": t, "repo": p["repo"], "docker_image": f"{release.REGISTRY}:{t}"}
            for t, p in release.pins().items()
        ]
        parquet = self.root / "local.parquet"

        def read(records):
            pq.write_table(pa.Table.from_pylist(records), parquet)
            expected = hashlib.sha256(parquet.read_bytes()).hexdigest()
            with patch.object(release, "PARQUET_SHA256", expected):
                return release.rows(self.cache, parquet)

        self.assertEqual(list(read(rows).values()), rows)
        with self.assertRaisesRegex(ValueError, "101 unique"):
            read(rows[:-1] + [rows[0]])
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            read(rows[:-1] + [dict(rows[-1], repo="wrong/repo")])
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            release.rows(self.cache, parquet)
        self.assertFalse(self.cache.exists())

    def test_local_native_files_fail_closed(self):
        with self.assertRaises(FileNotFoundError):
            release.upstream(self.cache, self.root)
        bad = self.root / next(iter(release.UPSTREAM_FILES))
        bad.parent.mkdir()
        bad.write_bytes(b"unverified")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            release.upstream(self.cache, self.root)
        self.assertFalse(self.cache.exists())

    def test_retries_then_revalidates_cache(self):
        body = b"example"
        digest = hashlib.sha256(body).hexdigest()
        self.network.side_effect = [TimeoutError(), io.BytesIO(body)]
        with (
            patch.object(release, "UPSTREAM_FILES", {"env/example.py": digest}),
            patch.object(release.time, "sleep"),
        ):
            root = release.upstream(self.cache)
            self.assertEqual(release.upstream(self.cache), root)
            (root / "env/example.py").write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                release.upstream(self.cache)
        self.assertEqual(self.network.call_count, 2)
        self.assertIn(release.UPSTREAM_REV, self.network.call_args.args[0])

    def test_bad_download_never_reaches_cache(self):
        self.network.side_effect = [io.BytesIO(b"invalid parquet")]
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            release.rows(self.cache)
        self.assertIn(release.DATASET_REV, self.network.call_args.args[0])
        self.assertFalse(list(self.cache.rglob("*")))
