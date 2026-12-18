"""Run inside a disposable image built from a generated task's tests/ directory.

docker run --rm --network none -v "$PWD/tests:/regression:ro" \
    ppbench-verifier python /regression/test_verifier.py -v
"""

import json
import os
import subprocess
import unittest
from pathlib import Path

from ppbench import load_dataset

LOGS = Path("/logs/verifier")
ANSWER = Path("/app/answer.md")
CONFIG = Path("/tests/config.json")


@unittest.skipUnless(CONFIG.is_file(), "requires the PPBench verifier image")
class VerifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = {}
        for record in load_dataset("golden"):
            cls.records.setdefault(record["pid"], record)
        assert len(cls.records) == 20

    def setUp(self):
        self.select_puzzle(next(iter(self.records)))

    def select_puzzle(self, pid):
        record = self.records[pid]
        CONFIG.write_text(
            json.dumps({"pid": pid, "puzzlink_url": record["puzzlink_url"]})
        )
        self.full = record["solution"]["moves_full"]
        self.required = record["solution"]["moves_required"]

    def check(self, moves, expected, *, fault=None):
        if moves is None:
            ANSWER.unlink(missing_ok=True)
        elif isinstance(moves, str):
            ANSWER.write_text(moves)
        else:
            ANSWER.write_text("```json\n" + json.dumps(moves) + "\n```\n")

        env = os.environ.copy()
        if fault:
            Path("/tmp/fault-injected").unlink(missing_ok=True)
            env.update(
                PYTHONPATH=str(Path(__file__).with_name("faults")),
                PPBENCH_TEST_FAULT=fault,
            )
        details_path = LOGS / "details.json"
        details_path.unlink(missing_ok=True)
        proc = subprocess.run(["/tests/test.sh"], env=env, timeout=240, check=False)
        details = json.loads(details_path.read_text())
        self.assertEqual(details["attempts_used"], len(details["attempts"]))
        reward = LOGS / "reward.txt"
        if expected is None:
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(reward.exists())
        else:
            self.assertEqual(proc.returncode, 0, details)
            self.assertEqual(reward.read_text().strip(), str(expected), details)
            self.assertIs(details["is_success"], bool(expected))
        return details

    def test_golden(self):
        for pid in self.records:
            self.select_puzzle(pid)
            for name, moves in [("full", self.full), ("required", self.required)]:
                with self.subTest(pid=pid, answer=name):
                    self.assertEqual(self.check(moves, 1)["rejected_by"], [])

    def test_newboard(self):
        for pid in self.records:
            self.select_puzzle(pid)
            for extra in ([], ["mouse,left,1,1"]):
                with self.subTest(pid=pid, extra=extra):
                    details = self.check(["newboard,1,1", *extra], 0)
                    self.assertIn("blocked_command", details["rejected_by"])
                    self.assertIn("problem_url_changed", details["rejected_by"])

    def test_blocked_commands(self):
        for pid in self.records:
            self.select_puzzle(pid)
            for action in (
                "editmode",
                "setconfig,irowake,true",
                "clear",
                "flushexcell",
            ):
                with self.subTest(pid=pid, action=action):
                    details = self.check([*self.full, action], 0)
                    # flushexcell raises in send_move before the pinned scorer
                    # can return its parsed moves for any of these puzzles.
                    if action == "flushexcell":
                        self.assertEqual(details["attempts_used"], 4)
                        self.assertEqual(
                            details["rejected_by"], ["deterministic_move_error"]
                        )
                    else:
                        self.assertIn("blocked_command", details["rejected_by"])

    def test_cursor(self):
        for pid in self.records:
            with self.subTest(pid=pid):
                self.select_puzzle(pid)
                self.check([*self.full, "cursor,1,1"], 1)

    def test_command_boundaries(self):
        self.check([*self.full, "cursor,1,1;setconfig,irowake,true"], 0)
        self.check([*self.full, " clear;Clear;unknown,editmode;playmode"], 1)

    def test_integrity_without_blocked_commands(self):
        details = self.check(self.full, 0, fault="replace")
        self.assertEqual(details["rejected_by"], ["problem_url_changed"])

    def test_malformed_move(self):
        details = self.check(["mouse"], 0)
        self.assertEqual(details["attempts_used"], 4)
        self.assertEqual(details["rejected_by"], ["deterministic_move_error"])
        for attempt in details["attempts"]:
            self.assertEqual(attempt["outcome"], "move_error")
            self.assertIn("JavaScriptError", attempt["traceback"])

    def test_transient_broken_pipe(self):
        details = self.check(self.full, 1, fault="pipe_once")
        self.assertEqual(details["attempts_used"], 2)
        self.assertIn("BrokenPipeError", details["attempts"][0]["traceback"])

    def test_persistent_broken_pipe(self):
        details = self.check(self.full, None, fault="pipe_always")
        self.assertEqual(details["attempts_used"], 4)
        for attempt in details["attempts"]:
            self.assertIn("BrokenPipeError", attempt["traceback"])

    def test_mixed_failures(self):
        details = self.check(["mouse"], None, fault="pipe_once")
        self.assertEqual(
            [a["outcome"] for a in details["attempts"]],
            ["error", "move_error", "move_error", "move_error"],
        )

    def test_stalled_node(self):
        details = self.check(self.full, 1, fault="stall")
        self.assertEqual(details["attempts_used"], 2)
        self.assertIn("timed out", details["attempts"][0]["traceback"])

    def test_missing_and_empty(self):
        for answer in (None, ""):
            with self.subTest(answer=answer):
                self.check(answer, 0)


if __name__ == "__main__":
    unittest.main()
