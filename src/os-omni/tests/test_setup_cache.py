"""Only verified initialization files may enter the Docker build."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from os_omni import setup_cache as cache


class SetupCacheTests(unittest.TestCase):
    def test_cache_routes_and_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            env = base / "environment"
            env.mkdir()
            path = "test/fixture/input.docx"
            url = cache.SETUP_REPO + "main/" + path
            step = {"type": "download", "url": url, "path": "/tmp/a.docx"}
            seed = {"url": url, "path": "/tmp/b.docx"}
            other = {"type": "download", "url": url + ".unknown"}
            task = {
                "init": {"params": {"steps": [step, other], "seed_downloads": [seed]}}
            }
            digest = hashlib.sha256(b"input").hexdigest()
            with patch.dict(cache.SETUP_DIGESTS, {path: digest}):
                with self.assertRaisesRegex(ValueError, "Missing setup input"):
                    cache.stage_inputs(task, env, base)
                source = base / "input.docx"
                source.write_bytes(b"wrong")
                with self.assertRaisesRegex(ValueError, "Wrong SHA-256"):
                    cache.stage_inputs(task, env, base)
                self.assertEqual(list(env.iterdir()), [])
                source.write_bytes(b"input")
                self.assertEqual(cache.stage_inputs(task, env, base), {path: digest})
            self.assertEqual(step["type"], "upload_file")
            self.assertEqual(step["path"], "/tmp/a.docx")
            self.assertEqual(step["local_path"], seed["host_path"])
            self.assertEqual(other["type"], "download")
            self.assertEqual((env / "setup-inputs/input.docx").read_bytes(), b"input")
            self.assertIn("COPY setup-inputs/", (env / "Dockerfile").read_text())

    def test_only_exact_download_script_is_staged(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "gate.jpeg").write_bytes(b"fixture")
            (base / "Dockerfile").touch()
            script = "download only"
            step = {"type": "run_bash", "script": script}
            other = {"type": "run_bash", "script": script + " and transform"}
            task = {"init": {"params": {"steps": [step, other]}}}
            with (
                patch.object(
                    cache,
                    "GIMP_DOWNLOAD_SHA256",
                    hashlib.sha256(script.encode()).hexdigest(),
                ),
                patch.dict(
                    cache.SETUP_DIGESTS,
                    {cache.GIMP_INPUT: hashlib.sha256(b"fixture").hexdigest()},
                ),
            ):
                cache.stage_inputs(task, base, base)
            self.assertEqual(step["type"], "upload_file")
            self.assertEqual(step["path"], "/tmp/helloworld_gimp/input.png")
            self.assertEqual(other["type"], "run_bash")
            self.assertEqual((base / "setup-inputs/gate.jpeg").read_bytes(), b"fixture")
