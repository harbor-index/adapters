"""Regression checks for task selection and verifier preflight."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from stabletoolbench.adapter import StableToolBenchAdapter, TEMPLATE


class GenerationTests(unittest.TestCase):
    def test_nonpositive_limit_is_rejected_before_downloading(self):
        with tempfile.TemporaryDirectory() as directory:
            for limit in (0, -1):
                with self.subTest(limit=limit), self.assertRaisesRegex(ValueError, "--limit"):
                    StableToolBenchAdapter(directory, limit=limit).run()

    def test_shell_clears_old_artifacts_even_if_grader_cannot_start(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            logs = root / "verifier"
            logs.mkdir()
            for name in ("reward.txt", "details.json"):
                (logs / name).write_text("1.0")
            # Stand in for the fixed container log mount and an unavailable interpreter.
            script = (TEMPLATE / "tests/test.sh").read_text().replace("/logs/verifier", '"$LOGS"')
            fake = root / "python"
            fake.write_text("#!/bin/sh\nexit 42\n")
            fake.chmod(0o755)
            result = subprocess.run(["sh", "-c", script], env={
                "PATH": f"{directory}:{os.defpath}", "LOGS": str(logs)
            })
            self.assertEqual(result.returncode, 42)
            self.assertEqual(list(logs.iterdir()), [])

    def test_release_keeps_original_movie_query_opt_in_only(self):
        from stabletoolbench.adapter import RELEASE_IDS, TASKS
        self.assertEqual(RELEASE_IDS, (608, 1073, 23982, 79620, 88193))
        self.assertEqual(set(TASKS), set(RELEASE_IDS) | {66018})
