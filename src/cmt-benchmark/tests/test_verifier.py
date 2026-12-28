"""Check the reward boundary without running the scorer on the host."""

import importlib.util
import json
import os
import signal
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cmt_benchmark.adapter import TEMPLATE

REFERENCE = {
    "index": 33,
    "type": "Other",
    "parameters": "$a;b;c;d$",
    "functions": r"$(c_s^\dagger, NC); (c_s, NC), (s,\uparrow,\downarrow)$",
    "solution": r"$\boxed{c}$",
}
TUPLE = r"\boxed{(a,c)}"


class VerifierTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location(
            "controller", TEMPLATE / "tests/grade.py"
        )
        self.controller = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.controller)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.controller.ANSWER = self.root / "answer.txt"
        self.controller.LOGS = self.root

    def run_controller(self, answer, *events):
        self.controller.ANSWER.write_text(answer)
        with (
            patch.object(os, "geteuid", return_value=0),
            patch.object(Path, "read_text", return_value=json.dumps(REFERENCE)),
            patch.object(subprocess, "run", side_effect=events) as run,
        ):
            self.controller.main()
        return [json.loads(call.kwargs["input"])[1] for call in run.call_args_list]

    def test_worker_failure_checks_reference_before_scoring_zero(self):
        for problem in (
            subprocess.TimeoutExpired("worker", 30),
            subprocess.CalledProcessError(-signal.SIGXCPU, "worker"),
            subprocess.CalledProcessError(1, "worker"),
        ):
            with self.subTest(problem=problem):
                control = subprocess.CompletedProcess("worker", 0, stdout="correct\n")
                calls = self.run_controller(TUPLE, problem, control)
                self.assertEqual(calls, [TUPLE, REFERENCE["solution"]])
                self.assertEqual((self.root / "reward.txt").read_text(), "0\n")
                self.assertEqual(
                    json.loads((self.root / "grade.json").read_bytes()),
                    {"index": 33, "status": "ungraded", "reward": 0},
                )

    def test_broken_reference_or_worker_is_a_trial_error(self):
        failure = subprocess.CalledProcessError(1, "worker")
        for answer, events in (
            (REFERENCE["solution"], [failure]),
            (TUPLE, [failure, failure]),
            (TUPLE, [failure, subprocess.CompletedProcess("worker", 0, "incorrect")]),
        ):
            with self.subTest(answer=answer, events=events):
                with self.assertRaises(subprocess.CalledProcessError):
                    self.run_controller(answer, *events)
                self.assertFalse((self.root / "reward.txt").exists())
                self.assertFalse((self.root / "grade.json").exists())

    @unittest.skipUnless(
        os.getenv("CMT_033_VERIFIER_IMAGE"),
        "Set CMT_033_VERIFIER_IMAGE to a local image built from cmt-033/tests",
    )
    def test_tuple_instead_of_scalar(self):
        run = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--pull=never",
                "--network=none",
                "--read-only",
                "--tmpfs",
                "/logs:size=16m",
                "-i",
                os.environ["CMT_033_VERIFIER_IMAGE"],
                "sh",
                "-ec",
                (
                    "mkdir -p /logs/artifacts; cat >/logs/artifacts/answer.txt; "
                    "/tests/test.sh; cat /logs/verifier/grade.json /logs/verifier/reward.txt"
                ),
            ],
            input=TUPLE,
            capture_output=True,
            text=True,
            timeout=90,
            check=True,
        )
        grade, reward = run.stdout.splitlines()
        self.assertEqual(reward, "0")
        self.assertEqual(
            json.loads(grade), {"index": 33, "status": "ungraded", "reward": 0}
        )
