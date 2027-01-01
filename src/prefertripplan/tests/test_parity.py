"""Offline checks that infrastructure failures are never scored. No model or Docker is used."""

import contextlib
import importlib.util
import io
import json
import tempfile
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "src" / "prefertripplan" / "task-template"


def module(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


compare = module(ROOT / "parity" / "compare.py")
build_db = module(TEMPLATE / "environment" / "build_db.py")


def detail(i: int, passed: bool = True) -> dict:
    value = {"rule": [passed, None]}
    return {"id": i, "delivered": True, "commonsense": value, "hard": value}


def episode(i: int, submitted: bool = True, stop: str = "verified") -> dict:
    return {"id": i, "submitted": submitted, "stop_reason": stop}


class CompareTest(unittest.TestCase):
    ids = {1, 2}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.original = Path(tmp.name, "original-1")
        self.harbor = Path(tmp.name, "harbor-1")
        self.original.mkdir()
        lines = "".join(json.dumps(detail(i)) + "\n" for i in self.ids)
        (self.original / "details.jsonl").write_text(lines)
        self.episodes([episode(i) for i in self.ids])
        for i in self.ids:
            self.trial(i)

    def episodes(self, items: list[dict]) -> None:
        text = "".join(json.dumps(x) + "\n" for x in items)
        (self.original / "trajectories.jsonl").write_text(text)

    def trial(self, i: int, report=None, trajectory=None, **result) -> None:
        folder = self.harbor / f"prefertripplan-{i:03d}__x"
        report = report or {"reward": 1, "detail": detail(i)}
        base = {"exception_info": None, "reward_valid": True}
        base["verifier_result"] = {"rewards": {"reward": float(report["reward"])}}
        files = {
            "result.json": base | result,
            "verifier/report.json": report,
            "agent/trajectory_upstream.json": trajectory or episode(i),
        }
        for name, content in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(json.dumps(content))

    def stops(self, run: Path, reason: str) -> None:
        with self.assertRaisesRegex(SystemExit, reason):
            compare.load(run, self.ids)

    def test_complete_runs_load(self):
        for run in (self.original, self.harbor):
            self.assertEqual(set(compare.load(run, self.ids)), self.ids)

    def test_micro_rates_count_single_checks(self):
        reached = {
            "commonsense": {f"c{i}": [i > 0, None] for i in range(8)},
            "hard": {"cost": [True, None], "room": [False, None], "x": [None, None]},
            "preferences": [{"passed": True}, {"passed": False}],
        }
        unreached = {"commonsense": {"c0": [False, None]}, "hard": None}
        row = {
            "local_constraint": json.dumps(
                {"room type": "private room", "cuisine": None}
            ),
            "preferences_json": json.dumps([{}, {}]),
        }
        rates = compare.micro({1: reached, 2: unreached}, {1: row, 2: row})
        self.assertEqual(list(rates.values()), [100 * 7 / 16, 25, 25])

    def test_outage_stops_the_original_side(self):
        self.episodes(
            [episode(1), episode(2, False, "error: InternalServerError: 503")]
        )
        self.stops(self.original, "task 2 has no result")

    def test_only_the_last_attempt_counts(self):
        failed = episode(2, False, "error: 503")
        self.episodes([episode(1), failed, episode(2)])
        self.assertEqual(set(compare.load(self.original, self.ids)), self.ids)

    def test_missing_trajectory_stops(self):
        self.episodes([episode(1)])
        self.stops(self.original, "trajectories for")

    def test_outage_stops_the_harbor_side(self):
        self.trial(2, {"reward": 0}, episode(2, False, "error: 503"))
        self.stops(self.harbor, "task 2 has no result")

    def test_missing_plan_without_an_error_is_a_zero(self):
        self.trial(2, {"reward": 0}, episode(2, False, "max_wall_seconds"))
        found = compare.load(self.harbor, self.ids)
        self.assertFalse(found[2]["Final Pass Rate (incl. Preferences)"])

    def test_error_after_a_plan_is_a_result(self):
        self.trial(2, None, episode(2, True, "error: 503"))
        self.assertEqual(set(compare.load(self.harbor, self.ids)), self.ids)

    def test_invalid_reward_stops(self):
        self.trial(2, reward_valid=False)
        self.stops(self.harbor, "not valid")

    def test_trial_exception_stops(self):
        self.trial(2, exception_info={"exception_type": "X"})
        self.stops(self.harbor, "exception")

    def test_reward_that_differs_from_the_report_stops(self):
        self.trial(2, verifier_result={"rewards": {"reward": 0.0}})
        self.stops(self.harbor, "does not match")

    def test_summary_can_be_recomputed_from_the_rounded_runs(self):
        runs = [50.0, round(1100 / 18, 6), round(700 / 18, 6)]
        self.assertEqual(compare.summary(runs), "50.00 ± 6.42")


@unittest.skipUnless(importlib.util.find_spec("pandas"), "grade.py needs pandas")
class GradeTest(unittest.TestCase):
    """main() with a stand-in evaluator; tests/differential.py covers the real one."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.logs = Path(tmp.name)
        (self.logs / "row.json").write_text('{"id": 1}')
        (self.logs / "plan.txt").write_text("Day 1:")
        self.grade = module(TEMPLATE / "tests" / "grade.py")

    def run_main(self, score=None) -> None:
        def passing(kind, split, plans, detailed_out):
            detailed_out.write_text("{}")
            return {self.grade.METRIC: 1}, None

        evaluator = types.SimpleNamespace(eval_score=score or passing)
        convert = types.SimpleNamespace(convert_plan_text=lambda text, day_base: [])
        with (
            mock.patch.multiple(
                self.grade,
                TESTS=self.logs,
                LOGS=self.logs,
                PLAN=self.logs / "plan.txt",
                flights_named_in=lambda text: None,
                load_evaluator=lambda flights: (evaluator, convert),
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.grade.main()

    def reward(self) -> str | None:
        path = self.logs / "reward.txt"
        return path.read_text().strip() if path.exists() else None

    def test_passing_plan(self):
        self.run_main()
        self.assertEqual(self.reward(), "1")

    def test_evaluator_crash_on_the_plan_scores_zero(self):
        def crash(*args, **kwargs):
            raise IndexError("malformed plan")

        self.run_main(crash)
        self.assertEqual(self.reward(), "0")

    def test_slow_plan_scores_zero(self):
        self.run_main(lambda *args, **kwargs: self.grade.on_timeout(None, None))
        self.assertEqual(self.reward(), "0")

    def test_failed_writes_give_no_reward(self):
        for name in ("plan.jsonl", "details.jsonl", "report.json"):
            with self.subTest(name):
                (self.logs / "reward.txt").write_text("1\n")  # left from an earlier run
                (self.logs / name).unlink(missing_ok=True)
                (self.logs / name).mkdir()
                with self.assertRaises(IsADirectoryError):
                    self.run_main()
                self.assertIsNone(self.reward())
                (self.logs / name).rmdir()

    def test_full_disk_and_missing_database_give_no_reward(self):
        for error in (
            OSError(28, "No space left"),
            FileNotFoundError("db"),
            MemoryError(),
        ):

            def fail(*args, error=error, **kwargs):
                raise error

            with self.subTest(error), self.assertRaises(type(error)):
                self.run_main(fail)
            self.assertIsNone(self.reward())


class DownloadTest(unittest.TestCase):
    def fetch(self, outcomes: list) -> tuple[list, bytes]:
        waits = []
        with (
            mock.patch.object(build_db.urllib.request, "urlopen", side_effect=outcomes),
            mock.patch.object(build_db.time, "sleep", side_effect=waits.append),
            mock.patch.object(
                build_db, "SHA256", build_db.hashlib.sha256(b"x").hexdigest()
            ),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            try:
                return waits, build_db.download("https://example.test").read()
            except SystemExit:
                return waits, b""

    def test_waits_after_429_then_succeeds(self):
        busy = urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
        self.assertEqual(self.fetch([busy, busy, io.BytesIO(b"x")]), ([5, 15], b"x"))

    def test_gives_up_after_the_last_attempt(self):
        errors = [OSError("down")] * 5
        self.assertEqual(self.fetch(errors), ([5, 15, 45, 90], b""))


if __name__ == "__main__":
    unittest.main()
