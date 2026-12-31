"""Negative fixtures for the verifier scoring path (score.py and test.sh).

Run:  python -m unittest discover -s tests -v      (from src/airs-bench)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "src" / "airs_bench"
sys.path.insert(0, str(HERE / "shared"))
import score  # noqa: E402

CFG = {"metric": "MAE", "worst": 10.0, "sota": 1.0, "optimal": 0.0, "lower_is_better": True}
OK = "--- EVALUATION RESULT ---\n{\"MAE\": %s}\n"


class ScoreUnit(unittest.TestCase):
    def reward(self, stdout, stderr="", rc=0, cfg=CFG):
        return score.score(stdout, stderr, rc, cfg)["reward"]

    def test_perfect_and_worst(self):
        self.assertEqual(self.reward(OK % "0.0"), 1.0)
        self.assertEqual(self.reward(OK % "10.0"), 0.0)

    def test_normalized_score_matches_upstream_notebook(self):
        # upstream normalize_score_log: an exact optimum uses |0.999 - opt| as the distance
        yelp = {"metric": "Accuracy", "worst": 0.18208, "sota": 0.778, "optimal": 1.0}
        a = score.score("--- EVALUATION RESULT ---\n{\"Accuracy\": 0.999}\n", "", 0, yelp)
        b = score.score("--- EVALUATION RESULT ---\n{\"Accuracy\": 1.0}\n", "", 0, yelp)
        self.assertAlmostEqual(a["normalized_score"], 5.143, places=3)
        self.assertAlmostEqual(b["normalized_score"], 5.143, places=3)
        self.assertEqual((a["reward"], b["reward"]), (1.0, 1.0))

    def test_exact_optimum_keeps_reward_one_when_lower_is_better(self):
        self.assertEqual(self.reward(OK % "0.0"), 1.0)  # s_opt = 0: upstream-style NS is tiny, reward stays 1

    def test_infinite_error_is_not_full_credit(self):
        with self.assertRaises(score.InfraError):
            self.reward("--- EVALUATION RESULT ---\n{\"MAE\": Infinity}\n")
        with self.assertRaises(score.InfraError):
            self.reward("--- EVALUATION RESULT ---\n{\"MAE\": -Infinity}\n")

    def test_nan_is_rejected(self):
        with self.assertRaises(score.InfraError):
            self.reward("--- EVALUATION RESULT ---\n{\"MAE\": NaN}\n")

    def test_wrong_metric_key_is_rejected(self):
        with self.assertRaises(score.InfraError):
            self.reward("--- EVALUATION RESULT ---\n{\"accuracy\": 0.8}\n")

    def test_trailing_braces_in_logs(self):
        out = (OK % "0.0") + 'Warning: cache stats {"hits": 3}\n'
        self.assertEqual(self.reward(out), 1.0)

    def test_last_block_wins_over_forged_one(self):
        forged = OK % "0.0"
        real = OK % "10.0"
        self.assertEqual(self.reward(forged + "noise\n" + real), 0.0)

    def test_no_result_block_is_invalid_submission(self):  # e.g. code-retrieval sys.exit()
        with self.assertRaises(score.InvalidSubmission):
            self.reward("Loading test set labels...\n")

    def test_nonzero_exit_classification(self):
        tb = "Traceback (most recent call last):\n  ...\n"
        with self.assertRaises(score.InvalidSubmission):
            self.reward("", tb + "ValueError: Invalid sample: shape mismatch", rc=1)
        with self.assertRaises(score.InvalidSubmission):
            self.reward("", "evaluate.py: error: Error loading submission_file: x", rc=2)
        with self.assertRaises(score.InfraError):
            self.reward(OK % "0.0", tb + "ModuleNotFoundError: No module named 'x'", rc=1)
        with self.assertRaises(score.InfraError):
            self.reward(OK % "0.0", "Killed", rc=137)
        with self.assertRaises(score.InfraError):  # printed a perfect score, then crashed
            self.reward(OK % "0.0", tb + "RuntimeError: boom", rc=2)

    def test_crash_after_result_is_unscored_for_any_exception_type(self):
        tb = "Traceback (most recent call last):\n  ...\n"
        for exc in ("RuntimeError: boom", "ValueError: late failure", "KeyError: 'x'"):
            with self.assertRaises(score.InfraError, msg=exc):
                self.reward(OK % "0.0", tb + exc, rc=1)

    def test_duplicate_json_keys_are_rejected(self):
        with self.assertRaises(score.InfraError):
            self.reward('--- EVALUATION RESULT ---\n{"MAE": 0.0, "MAE": 10.0}\n')
        with self.assertRaises(score.InfraError):
            self.reward('--- EVALUATION RESULT ---\n{"MAE": 10.0, "mae": 0.0}\n')


class VerifierScript(unittest.TestCase):
    """test.sh with stub downloader / evaluator (non-root, so it runs without the grader user)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.tests, self.ws, self.logs = self.tmp / "tests", self.tmp / "ws", self.tmp / "logs"
        for d in (self.tests, self.ws, self.logs):
            d.mkdir()
        tpl = HERE / "task-template" / "tests" / "test.sh"
        shutil.copy2(tpl, self.tests / "test.sh")
        shutil.copy2(HERE / "shared" / "score.py", self.tests / "score.py")
        (self.tests / "score_config.json").write_text(json.dumps(CFG))
        (self.ws / "submission.csv").write_text("x\n1\n")
        self.stub("download_data.py", "import sys")
        self.stub(
            "evaluate_prepare.py",
            "import argparse, shutil, os\n"
            "p = argparse.ArgumentParser()\n"
            "p.add_argument('--global-shared-data-dir'); p.add_argument('--agent-data-mount-dir')\n"
            "p.add_argument('--agent-log-dir'); a = p.parse_args()\n"
            "shutil.copy2(os.path.join(a.agent_log_dir, 'submission.csv'), a.agent_data_mount_dir)",
        )
        self.stub("evaluate.py", "print('--- EVALUATION RESULT ---'); print('{\"MAE\": 0.0}')")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def stub(self, name, body):
        (self.tests / name).write_text(body + "\n")

    def run_script(self):
        env = dict(os.environ, TESTS_DIR=str(self.tests), WORKSPACE=str(self.ws), LOGS_DIR=str(self.logs))
        return subprocess.run(["bash", str(self.tests / "test.sh")], env=env, capture_output=True, text=True)

    def reward(self):
        f = self.logs / "reward.txt"
        return float(f.read_text()) if f.exists() else None

    def test_reference_scores_one(self):
        r = self.run_script()
        self.assertEqual((r.returncode, self.reward()), (0, 1.0), r.stderr)

    def test_missing_submission_scores_zero(self):
        (self.ws / "submission.csv").unlink()
        self.assertEqual((self.run_script().returncode, self.reward()), (0, 0.0))

    def test_symlinked_submission_scores_zero(self):
        (self.ws / "real.csv").write_text("x\n1\n")
        (self.ws / "submission.csv").unlink()
        (self.ws / "submission.csv").symlink_to(self.ws / "real.csv")
        self.assertEqual((self.run_script().returncode, self.reward()), (0, 0.0))

    def test_downloader_failure_is_unscored(self):
        self.stub("download_data.py", "raise SystemExit(2)")
        r = self.run_script()
        self.assertEqual((r.returncode, self.reward()), (1, None))

    def test_evaluator_crash_after_printing_score_is_unscored(self):
        self.stub(
            "evaluate.py",
            "import sys\nprint('--- EVALUATION RESULT ---'); print('{\"MAE\": 0.0}')\n"
            "sys.stderr.write('RuntimeError: boom\\n'); sys.exit(2)",
        )
        r = self.run_script()
        self.assertEqual((r.returncode, self.reward()), (1, None))

    def test_valueerror_after_printing_result_is_unscored(self):
        self.stub(
            "evaluate.py",
            "print('--- EVALUATION RESULT ---'); print('{\"MAE\": 0.0}')\nraise ValueError('late')",
        )
        r = self.run_script()
        self.assertEqual((r.returncode, self.reward()), (1, None))

    def test_invalid_submission_scores_zero(self):
        self.stub("evaluate.py", "raise ValueError('Invalid sample: shape mismatch')")
        r = self.run_script()
        self.assertEqual((r.returncode, self.reward()), (0, 0.0))

    def test_stale_reward_is_removed(self):
        (self.logs / "reward.txt").write_text("1.0\n")
        self.stub("download_data.py", "raise SystemExit(2)")
        self.run_script()
        self.assertIsNone(self.reward())


if __name__ == "__main__":
    unittest.main()
