import json
from pathlib import Path
import tempfile
import unittest

import yaml

from gamelogicbench.paired import (
    PILOT, SIDES, TASKS, check_cells, metrics, overlap, save, validate_config,
)


class PairedChecks(unittest.TestCase):
    def test_sampling_matches_job(self):
        root = Path(__file__).resolve().parents[1]
        job = yaml.safe_load((root / 'run_gamelogicbench_parity.yaml').read_text())
        self.assertEqual(list(TASKS), job['datasets'][0]['task_names'])
        self.assertEqual([sum(t.startswith(k) for t in TASKS)
                          for k in ('atom', 'combo', 'repo')], [10, 8, 6])
        self.assertEqual(len(set(PILOT)), 6)

    def test_bad_cells_do_not_turn_into_scores(self):
        expected = [dict(scenario="a", seed=i) for i in [1, 2]]
        good = [dict(c, task="t", passed=True, outcome="pass") for c in expected]
        self.assertEqual(check_cells(good, expected, "t"), 1)
        fail = dict(good[1], passed=False, outcome="controller_invalid")
        self.assertEqual(check_cells([good[0], fail], expected, "t"), 0)
        for bad in (good[0], dict(fail, seed=3), dict(fail, task="other"),
                    dict(fail, passed=0), dict(fail, outcome="infra_error"),
                    dict(fail, usable=False)):
            with self.assertRaises(ValueError):
                check_cells([good[0], bad], expected, "t")

    def test_ranges_touch_and_sample_sem(self):
        runs = [{s: {t: {"reward": int(i < n)}
                     for i, t in enumerate(TASKS)} for s, n in zip(SIDES, counts)}
                for counts in [(2, 2), (3, 1), (3, 2)]]
        overall, atom, combo, repo = metrics(runs)
        self.assertTrue(overlap(overall))
        self.assertEqual(overall["original"], "11.1111 ± 1.3889")
        self.assertEqual(overall["harbor"], "6.9444 ± 1.3889")
        self.assertEqual(atom["original_runs"], [20, 30, 30])
        self.assertEqual(combo["harbor_runs"], repo["original_runs"])
        self.assertFalse(overlap(dict(overall, harbor_runs=[0, 1, 2])))

    def test_lock_excludes_secrets_and_overwrites(self):
        cfg = dict(model="gpt-5-mini", codex="0.144.1", endpoint_host="app.ppapi.ai",
                   harbor_commit="1"*40, adapter_commit="2"*40,
                   driver_sha256="3"*64, image_digest="sha256:"+"4"*64)
        validate_config(cfg)
        for change in (dict(api_key="dummy"), dict(codex="latest"), dict(model="other"),
                       dict(image_digest="tag"), dict(endpoint_host="user@host")):
            with self.assertRaises(ValueError):
                validate_config(dict(cfg, **change))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'lock.json'
            save(path, cfg)
            with self.assertRaises(FileExistsError):
                save(path, {})
            self.assertEqual(json.loads(path.read_text()), cfg)


class ClockEvidence(unittest.TestCase):
    def test_clock_skew_needs_a_bound_native_receipt(self):
        from datetime import datetime, timedelta, timezone
        from gamelogicbench.paired import check_time, digest

        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            now = datetime.now(timezone.utc)
            save(stage / "start.json", {"started": (now-timedelta(seconds=20)).isoformat()})
            path = stage / "status.json"
            finished = now-timedelta(seconds=75)
            with self.assertRaisesRegex(ValueError, "Clock discrepancy"):
                check_time(stage, "task", "original", path, finished)
            proof = {"offset_seconds": 70}
            for i, name in enumerate(("task.original.log", "prompt.txt", "trajectory.jsonl", "status.json")):
                f = stage / name
                f.write_text(name)
                proof[name] = dict(sha256=digest(f),
                                   host_created=(now-timedelta(seconds=8-i)).isoformat())
            receipt = stage / "task.host-clock.json"
            save(receipt, proof)
            self.assertEqual(check_time(stage, "task", "original", path, finished), digest(receipt))
            with self.assertRaisesRegex(ValueError, "Clock discrepancy"):
                check_time(stage, "task", "harbor", path, finished)
            with self.assertRaisesRegex(ValueError, "Unverified VM clock"):
                check_time(stage, "task", "original", path, finished-timedelta(hours=1))
            path.write_text("changed")
            with self.assertRaisesRegex(ValueError, "Clock evidence changed"):
                check_time(stage, "task", "original", path, finished)
