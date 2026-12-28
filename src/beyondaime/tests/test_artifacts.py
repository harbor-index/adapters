"""Synthetic Harbor records for completion, grading and transfer checks."""

import json
import tempfile
import unittest
from pathlib import Path

from check_artifacts import ANSWER, NAMESPACE, TASKS, check_job


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj))


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.job = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ids = sorted(TASKS)[:2]
        self.stats = {
            "n_completed_trials": 2,
            "n_errored_trials": 0,
            "n_cancelled_trials": 0,
            "n_retries": 0,
        }
        self.summary = {"finished_at": "now", "n_total_trials": 2, "stats": self.stats}
        write(self.job / "result.json", self.summary)
        self.locks = []
        for i, name in enumerate(self.ids):
            trial = self.job / f"trial-{i}"
            task = {"name": name, "digest": "sha256:" + str(i) * 64}
            self.locks.append({"task": task})
            write(trial / "lock.json", self.locks[-1])
            self.record = {
                "trial_name": trial.name,
                "task_name": f"{NAMESPACE}/{name}",
                "finished_at": "now",
                "exception_info": None,
                "reward_valid": True,
                "verifier_result": {"rewards": {"reward": i}},
            }
            write(trial / "result.json", self.record)
            write(trial / "verifier/reward.txt", i)
            self.entry = {
                "source": ANSWER,
                "destination": "artifacts" + ANSWER,
                "type": "file",
                "status": "ok",
            }
            write(trial / "artifacts/manifest.json", [self.entry])
            write(trial / self.entry["destination"], i)
        write(self.job / "lock.json", {"trials": self.locks})
        self.last = self.job / "trial-1"

    def test_requires_every_answer_transfer(self):
        self.assertEqual(check_job(self.job, self.ids), 2)
        manifest = self.last / "artifacts/manifest.json"
        for entries in (
            [],
            [dict(self.entry, status="failed")],
            [self.entry, self.entry],
        ):
            with self.subTest(entries=entries):
                write(manifest, entries)
                with self.assertRaisesRegex(ValueError, "trial-1"):
                    check_job(self.job, self.ids)
        write(manifest, [self.entry])
        (self.last / self.entry["destination"]).unlink()
        with self.assertRaisesRegex(ValueError, "trial-1"):
            check_job(self.job, self.ids)

    def test_completed_does_not_imply_valid(self):
        for change in (
            {"finished_at": None},
            {"reward_valid": False},
            {"exception_info": {"exception_type": "ApiError"}},
            {"verifier_result": None},
            {"verifier_result": {"rewards": {"reward": 0.5}}},
            {"verifier_result": {"rewards": {"reward": 0}}},
        ):
            with self.subTest(change=change):
                write(self.last / "result.json", {**self.record, **change})
                with self.assertRaisesRegex(ValueError, "trial-1"):
                    check_job(self.job, self.ids)

    def test_incomplete_jobs_and_retries_require_review(self):
        for field in ("n_cancelled_trials", "n_retries", "n_completed_trials"):
            with self.subTest(field=field):
                stats = dict(self.stats, **{field: 1})
                write(self.job / "result.json", dict(self.summary, stats=stats))
                with self.assertRaisesRegex(ValueError, "completed trials"):
                    check_job(self.job, self.ids)
        write(self.job / "result.json", self.summary)
        (self.last / "result.json").unlink()
        with self.assertRaisesRegex(ValueError, "completed trials"):
            check_job(self.job, self.ids)

    def test_timeout_keeps_a_valid_score(self):
        self.stats["n_errored_trials"] = 1
        write(self.job / "result.json", self.summary)
        with self.assertRaisesRegex(ValueError, "unexplained"):
            check_job(self.job, self.ids)
        self.record["exception_info"] = {"exception_type": "AgentTimeoutError"}
        write(self.last / "result.json", self.record)
        self.assertEqual(check_job(self.job, self.ids), 2)

    def test_confirmed_absence_only_excuses_a_missing_zero(self):
        first = self.job / "trial-0"
        (first / self.entry["destination"]).unlink()
        write(first / "artifacts/manifest.json", [dict(self.entry, status="failed")])
        with self.assertRaisesRegex(ValueError, "trial-0"):
            check_job(self.job, self.ids)
        self.assertEqual(
            check_job(self.job, self.ids, confirmed_missing=(self.ids[0],)), 2
        )
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            check_job(self.job, self.ids, confirmed_missing=tuple(self.ids))

    def test_coverage_and_task_identity(self):
        with self.assertRaisesRegex(ValueError, "completed trials"):
            check_job(self.job)
        with self.assertRaisesRegex(ValueError, "distinct"):
            check_job(self.job, [self.ids[0]] * 2)
        other = self.job / "other"
        write(other / "lock.json", {"trials": self.locks})
        self.assertEqual(check_job(self.job, self.ids, compare_with=other), 2)
        self.locks[1]["task"]["digest"] = "sha256:" + "a" * 64
        write(other / "lock.json", {"trials": self.locks})
        with self.assertRaisesRegex(ValueError, "content digests"):
            check_job(self.job, self.ids, compare_with=other)
        for bad in (self.locks[0], self.locks[1]):
            write(self.last / "lock.json", bad)
            with self.assertRaisesRegex(ValueError, "mismatched"):
                check_job(self.job, self.ids)
