"""Tests for scoring both sides' parity runs with one rule for failed calls."""

import contextlib
import csv
import importlib.util
import io
import json
import math
import tempfile
import unittest
from pathlib import Path

PARITY = Path(__file__).resolve().parents[1] / "parity"
FAIL = "Failed to obtain answer via API."


def load_score_runs():
    spec = importlib.util.spec_from_file_location("score_runs", PARITY / "score_runs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Runs:
    """Writes original-side predictions files and Harbor job dirs into a temp dir."""

    def __init__(self, test: unittest.TestCase):
        self.root = Path(test.enterContext(tempfile.TemporaryDirectory()))

    def original(self, name: str, rows: dict[int, str | float]) -> str:
        """rows: index -> score, or FAIL for the harness's fail message."""
        path = self.root / name / "predictions.jsonl"
        path.parent.mkdir(parents=True)
        lines = []
        for index, value in rows.items():
            failed = value == FAIL
            lines.append(json.dumps({"index": index, "prediction": FAIL if failed else "``A``",
                                     "score": 0.0 if failed else float(value), "failed": failed}))
        path.write_text("\n".join(lines) + "\n")
        return str(path)

    def harbor(self, name: str, rows: dict[int, float | str]) -> str:
        """rows: index -> reward, or an exception type name for a trial that ended with an error."""
        job = self.root / name
        job.mkdir()
        (job / "result.json").write_text(json.dumps({"id": "job"}))  # job-level file, no task_name
        for index, value in rows.items():
            trial = job / f"mmsi-bench-{index}__abc{index}"
            trial.mkdir()
            error = value if isinstance(value, str) else None
            result = {
                "task_name": f"openrobotlab/mmsi-bench-{index}",
                "reward_valid": error in (None, "AgentTimeoutError"),
                "verifier_result": {"rewards": {"reward": 0.0 if error else float(value)}},
                "exception_info": {"exception_type": error, "exception_message": "x"} if error else None,
            }
            (trial / "result.json").write_text(json.dumps(result))
        return str(job)


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.module = load_score_runs()
        self.runs = Runs(self)

    def test_failed_calls_are_left_out_on_both_sides_alike(self):
        original = [self.runs.original("o1", {0: 1, 1: 0, 2: FAIL, 3: 1})]
        harbor = [self.runs.harbor("h1", {0: 1, 1: 1, 2: 1, 3: "UnknownApiError"})]
        summary = self.module.summarize([[original[0]]], [[harbor[0]]], subset=[0, 1, 2, 3])
        self.assertEqual(summary["left_out"], [2, 3])
        self.assertEqual(summary["scored_questions"], 2)
        self.assertEqual(summary["original_runs"], [50.0])
        self.assertEqual(summary["harbor_runs"], [100.0])
        self.assertEqual(summary["original_failed"], [1])
        self.assertEqual(summary["harbor_failed"], [1])

    def test_a_rerun_fills_in_a_failed_question(self):
        main = self.runs.original("o1", {0: 1, 1: FAIL})
        rerun = self.runs.original("o1-rerun", {1: 1})
        harbor = self.runs.harbor("h1", {0: 1, 1: 0})
        summary = self.module.summarize([[main, rerun]], [[harbor]], subset=[0, 1])
        self.assertEqual(summary["left_out"], [])
        self.assertEqual((summary["original_runs"], summary["harbor_runs"]), ([100.0], [50.0]))
        self.assertEqual(summary["original_failed"], [0])

    def test_the_first_answer_is_kept(self):
        main = self.runs.harbor("h1", {0: 1})
        again = self.runs.harbor("h1-rerun", {0: 0})
        original = self.runs.original("o1", {0: 1})
        summary = self.module.summarize([[original]], [[main, again]], subset=[0])
        self.assertEqual(summary["harbor_runs"], [100.0])

    def test_any_harbor_error_is_a_failed_call(self):
        # Harbor gives AgentTimeoutError a valid 0; for parity it is still a call without an answer.
        original = self.runs.original("o1", {0: 1, 1: 1})
        harbor = self.runs.harbor("h1", {0: 1, 1: "AgentTimeoutError"})
        summary = self.module.summarize([[original]], [[harbor]], subset=[0, 1])
        self.assertEqual(summary["left_out"], [1])

    def test_a_missing_question_is_a_failed_call(self):
        original = self.runs.original("o1", {0: 1, 1: 0})
        harbor = self.runs.harbor("h1", {0: 1})
        summary = self.module.summarize([[original]], [[harbor]], subset=[0, 1])
        self.assertEqual((summary["left_out"], summary["harbor_failed"]), ([1], [1]))

    def test_questions_outside_the_subset_are_ignored(self):
        original = self.runs.original("o1", {0: 1, 5: 0})
        harbor = self.runs.harbor("h1", {0: 1, 6: "UnknownApiError"})
        summary = self.module.summarize([[original]], [[harbor]], subset=[0])
        self.assertEqual((summary["original_runs"], summary["harbor_runs"], summary["left_out"]), ([100.0], [100.0], []))

    def test_a_question_left_out_in_one_run_is_left_out_of_every_run(self):
        o1 = self.runs.original("o1", {0: 1, 1: 1})
        o2 = self.runs.original("o2", {0: 1, 1: FAIL})
        h1 = self.runs.harbor("h1", {0: 0, 1: 1})
        h2 = self.runs.harbor("h2", {0: 1, 1: 1})
        summary = self.module.summarize([[o1], [o2]], [[h1], [h2]], subset=[0, 1])
        self.assertEqual(summary["left_out"], [1])
        self.assertEqual((summary["original_runs"], summary["harbor_runs"]), ([100.0, 100.0], [0.0, 100.0]))

    def test_two_trials_for_one_task_in_a_job_are_refused(self):
        job = Path(self.runs.harbor("h1", {0: 1}))
        (job / "mmsi-bench-0__second").mkdir()
        (job / "mmsi-bench-0__second" / "result.json").write_text(
            (job / "mmsi-bench-0__abc0" / "result.json").read_text()
        )
        with self.assertRaises(ValueError):
            self.module.load_harbor(job)

    def test_a_question_listed_twice_in_the_subset_is_refused(self):
        # Counting question 15 twice would turn 1 of 2 correct into 2 of 3.
        original = self.runs.original("o1", {15: 1, 43: 0})
        harbor = self.runs.harbor("h1", {15: 1, 43: 0})
        with self.assertRaisesRegex(ValueError, r"more than once: \[15\]"):
            self.module.summarize([[original]], [[harbor]], subset=[15, 15, 43])

    def test_two_rows_for_one_question_in_a_predictions_file_are_refused(self):
        path = Path(self.runs.original("o1", {0: 1, 1: 0}))
        path.write_text(path.read_text() + json.dumps({"index": 0, "prediction": "``B``", "score": 0.0, "failed": False}) + "\n")
        with self.assertRaisesRegex(ValueError, "more than one row for question 0"):
            self.module.load_original(path)


class StatsTests(unittest.TestCase):
    def setUp(self):
        self.module = load_score_runs()

    def test_mean_and_sample_sem(self):
        mean, sem = self.module.mean_sem([30.0, 32.0, 34.0])
        self.assertEqual(mean, 32.0)
        self.assertTrue(math.isclose(sem, math.sqrt(8 / 6)))  # sqrt(sum sq. dev. / (n (n - 1)))

    def test_sem_needs_two_runs(self):
        self.assertIsNone(self.module.mean_sem([30.0])[1])

    def test_ranges_overlap(self):
        self.assertTrue(self.module.ranges_overlap([30.0, 33.0], [33.0, 36.0]))
        self.assertFalse(self.module.ranges_overlap([30.0, 32.0], [33.0, 36.0]))


class CliTests(unittest.TestCase):
    def test_prints_the_table_and_writes_json(self):
        module = load_score_runs()
        runs = Runs(self)
        subset = runs.root / "subset.txt"
        subset.write_text("0\n1\n")
        out = runs.root / "summary.json"
        argv = [
            "--subset", str(subset), "--json", str(out),
            "--original", runs.original("o1", {0: 1, 1: 0}), runs.original("o2", {0: 1, 1: 1}),
            "--harbor", runs.harbor("h1", {0: 1, 1: 1}), runs.harbor("h2", {0: 0, 1: 1}),
        ]
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            module.main(argv)
        summary = json.loads(out.read_text())
        self.assertEqual(summary["original"], "75.00 ± 25.00")
        self.assertEqual(summary["harbor"], "75.00 ± 25.00")
        self.assertTrue(summary["ranges_overlap"])
        self.assertIn("75.00 ± 25.00", stdout.getvalue())

    def test_writes_per_question_scores_and_failure_flags(self):
        module = load_score_runs()
        runs = Runs(self)
        subset = runs.root / "subset.txt"
        subset.write_text("0\n1\n2\n")
        out = runs.root / "per_question.csv"
        argv = [
            "--subset", str(subset), "--per-question", str(out),
            "--original", runs.original("o1", {0: 1, 1: 0, 2: FAIL}),
            "--harbor", runs.harbor("h1", {0: 0, 1: 0, 2: 1}),
        ]
        with contextlib.redirect_stdout(io.StringIO()):
            module.main(argv)
        rows = list(csv.DictReader(out.open(encoding="utf-8")))
        self.assertEqual([r["index"] for r in rows], ["0", "1", "2"])
        self.assertEqual([(r["original_1_score"], r["original_1_failed"]) for r in rows],
                         [("1", "0"), ("0", "0"), ("0", "1")])
        self.assertEqual([(r["harbor_1_score"], r["harbor_1_failed"]) for r in rows],
                         [("0", "0"), ("0", "0"), ("1", "0")])
        self.assertEqual([r["scored"] for r in rows], ["1", "1", "0"])


if __name__ == "__main__":
    unittest.main()
