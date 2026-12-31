"""Offline grader checks. Never start a worker or signal a real process."""

import importlib.util
import json
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

path = Path(__file__).parents[1] / "src/codeassay/task-template/tests/grade.py"
spec = importlib.util.spec_from_file_location("grade", path)
grade = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"pytest": SimpleNamespace(__version__="mock")}):
    spec.loader.exec_module(grade)

IDS = ["tests/test_solution.py::test_one", "tests/test_solution.py::test_two"]
PASSED = [[i, step, "passed"] for i in IDS for step in ("setup", "call", "teardown")]


class Grading(unittest.TestCase):
    def score(self, *packets, status=0, output=""):
        def worker(*args, **kwargs):
            self.assertEqual(kwargs["user"], grade.NOBODY.pw_uid)
            self.assertEqual(kwargs["timeout"], 180)
            with socket.fromfd(
                kwargs["pass_fds"][0], socket.AF_UNIX, socket.SOCK_SEQPACKET
            ) as sock:
                for packet in packets:
                    sock.sendall(
                        packet
                        if isinstance(packet, bytes)
                        else json.dumps(packet).encode()
                    )
            return subprocess.CompletedProcess(args, status, output, output)

        with (
            patch.object(grade.os.path, "isfile", return_value=True),
            patch.object(grade, "stage"),
            patch.object(grade, "adopt_descendants"),
            patch.object(grade.subprocess, "run", side_effect=worker),
            patch.object(grade, "kill_leftovers") as cleanup,
        ):
            result = grade.grade()
            cleanup.assert_called_once()
            return result

    def test_diagnostics_do_not_decide(self):
        self.assertTrue(self.score(IDS, PASSED, output="3 passed in 0.01s\n"))
        transcript = (
            "FAILED tests/test_zz_sentinel.py::test_sentinel - assert False\n"
            "1 failed, 6 passed in 0.01s\n"
        )
        self.assertFalse(self.score(status=1, output=transcript))
        self.assertFalse(self.score(IDS, PASSED, status=1))

    def test_incomplete_or_invalid(self):
        for packets in (
            (),
            (IDS,),
            ([], []),
            (IDS, PASSED[:-1]),
            (IDS, PASSED[:3]),
            (IDS, PASSED * 2),
            (IDS * 2, PASSED * 2),
            (IDS, PASSED, []),
            (IDS, b"invalid"),
            (IDS, PASSED[:-1] + [[IDS[-1], "teardown", "skipped"]]),
        ):
            with self.subTest(packets=packets):
                self.assertFalse(self.score(*packets))


class Cleanup(unittest.TestCase):
    def test_only_adopted_children(self):
        with (
            patch.object(grade, "children", side_effect=[[12], [34], []]),
            patch.object(grade.os, "kill") as kill,
            patch.object(grade.time, "sleep"),
        ):
            grade.kill_leftovers()
            self.assertEqual([c.args for c in kill.call_args_list], [(12, 9), (34, 9)])

    def test_final_wait_and_exhaustion(self):
        for last in ([], [12]):
            with (
                tempfile.TemporaryDirectory() as logs,
                patch.object(grade, "LOGS", logs),
                patch.object(grade, "grade", side_effect=grade.kill_leftovers),
                patch.object(grade, "children", side_effect=[[12]] * 50 + [last]),
                patch.object(grade.os, "kill") as kill,
                patch.object(grade.time, "sleep") as sleep,
            ):
                if last:
                    with self.assertRaisesRegex(RuntimeError, "50 sweeps"):
                        grade.main()
                    self.assertFalse((Path(logs) / "reward.txt").exists())
                else:
                    grade.kill_leftovers()
                self.assertEqual(kill.call_count, 50)
                self.assertEqual(sleep.call_count, 50)


if __name__ == "__main__":
    unittest.main()
