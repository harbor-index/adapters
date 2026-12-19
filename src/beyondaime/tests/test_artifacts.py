import json
import tempfile
import unittest
from pathlib import Path

from check_artifacts import ANSWER, check_job


class ArtifactTests(unittest.TestCase):
    def test_requires_every_answer_transfer(self):
        job = Path(self.enterContext(tempfile.TemporaryDirectory()))
        summary = {
            "finished_at": "2026-12-19T00:00:00Z",
            "n_total_trials": 2,
            "stats": {"n_completed_trials": 2},
        }
        (job / "result.json").write_text(json.dumps(summary))
        entry = {
            "source": ANSWER,
            "destination": "artifacts" + ANSWER,
            "type": "file",
            "status": "ok",
        }
        for name in ("first", "second"):
            file = job / name / entry["destination"]
            file.parent.mkdir(parents=True)
            file.touch()
            (job / name / "result.json").write_text("{}")
            manifest = job / name / "artifacts/manifest.json"
            manifest.write_text(json.dumps([entry]))
        self.assertEqual(check_job(job), 2)

        manifest = job / "second/artifacts/manifest.json"
        for entries in ([], [dict(entry, status="failed")], [entry, entry]):
            with self.subTest(entries=entries):
                manifest.write_text(json.dumps(entries))
                with self.assertRaisesRegex(ValueError, "second"):
                    check_job(job)
        manifest.write_text(json.dumps([entry]))
        (job / "second" / entry["destination"]).unlink()
        with self.assertRaisesRegex(ValueError, "second"):
            check_job(job)
        (job / "second/result.json").unlink()
        with self.assertRaisesRegex(ValueError, "completed trials"):
            check_job(job)
