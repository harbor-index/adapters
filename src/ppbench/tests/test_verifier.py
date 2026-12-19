"""Run inside a disposable image built from a generated task's tests/ directory.

docker run --rm --network none -v "$PWD/tests:/regression:ro" \
    ppbench-verifier python /regression/test_verifier.py -v
"""

import json
import os
import subprocess
import time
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
        ANSWER.unlink(missing_ok=True)
        if isinstance(moves, bytes):
            ANSWER.write_bytes(moves)
        elif isinstance(moves, str):
            ANSWER.write_text(moves)
        elif moves is not None:
            ANSWER.write_text("```json\n" + json.dumps(moves) + "\n```\n")
        return self.run_verifier(expected, fault)

    def run_verifier(self, expected, fault=None):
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

    def check_static_rejection(self, answer, reason):
        details = self.check(answer, 0, fault="pipe_always")
        self.assertEqual(details["rejected_by"], reason)
        self.assertEqual(details["attempts"], [])
        self.assertFalse(Path("/tmp/fault-injected").exists())
        return details

    def test_golden(self):
        for pid in self.records:
            self.select_puzzle(pid)
            for name, moves in [("full", self.full), ("required", self.required)]:
                with self.subTest(pid=pid, answer=name):
                    self.assertEqual(self.check(moves, 1)["rejected_by"], "none")

    def test_newboard(self):
        for pid in self.records:
            self.select_puzzle(pid)
            for extra in ([], ["mouse,left,1,1"]):
                with self.subTest(pid=pid, extra=extra):
                    self.check_static_rejection(["newboard,1,1", *extra], "blocklist")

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
                    self.check_static_rejection([*self.full, action], "blocklist")

    def test_cursor(self):
        for pid in self.records:
            with self.subTest(pid=pid):
                self.select_puzzle(pid)
                self.check([*self.full, "cursor,1,1"], 1)

    def test_command_boundaries(self):
        self.check_static_rejection(
            [*self.full, "cursor,1,1;setconfig,irowake,true"], "blocklist"
        )
        self.check_static_rejection(["clear", *self.full], "blocklist")
        self.check([*self.full, " clear;Clear;unknown,editmode;playmode"], 1)

    def test_integrity_without_blocked_commands(self):
        details = self.check(self.full, 0, fault="replace")
        self.assertEqual(details["rejected_by"], "integrity")

    def test_malformed_move(self):
        details = self.check(["mouse"], 0)
        self.assertEqual(details["attempts_used"], 4)
        self.assertEqual(details["rejected_by"], "move_error")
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
        details = self.check(["mouse"], 0, fault="pipe_once")
        self.assertEqual(details["rejected_by"], "move_error")
        self.assertEqual(
            [a["outcome"] for a in details["attempts"]],
            ["error", "move_error", "move_error", "move_error"],
        )

    def test_two_identical_move_errors_required(self):
        details = self.check(["mouse"], 0, fault="pipe_twice")
        self.assertEqual(details["rejected_by"], "move_error")
        details = self.check(["mouse"], None, fault="pipe_thrice")
        self.assertEqual(details["rejected_by"], "none")
        self.assertEqual(
            [a["outcome"] for a in details["attempts"]],
            ["error", "error", "error", "move_error"],
        )

    def test_stalled_node(self):
        details = self.check(self.full, 1, fault="stall")
        self.assertEqual(details["attempts_used"], 2)
        self.assertIn("timed out", details["attempts"][0]["traceback"])

    def test_missing_and_empty(self):
        for answer in (None, ""):
            with self.subTest(answer=answer):
                self.check_static_rejection(answer, "read")

    def test_non_regular_answer(self):
        ANSWER.unlink(missing_ok=True)
        ANSWER.mkdir()
        self.addCleanup(ANSWER.rmdir)
        details = self.run_verifier(0)
        self.assertEqual(details["rejected_by"], "read")
        self.assertEqual(details["attempts_used"], 0)

    def test_oversize_answer(self):
        self.check_static_rejection(b"[]" + b" " * 4_999_999, "read")

    def test_parse_errors(self):
        for data, error in (
            ("[" * 10_000 + "]" * 10_000, "RecursionError"),
            ("[" + "1" * 5_000 + "]", "ValueError"),
        ):
            with self.subTest(error=error):
                details = self.check_static_rejection(f"```json\n{data}\n```", "parse")
                self.assertEqual(details["error"], error)

    def test_upstream_parsing(self):
        self.check(b"\xff\n```\n" + json.dumps(self.full).encode() + b"\n```", 1)
        self.check(json.dumps(self.full), 1)
        for value in ({"answer": self.full}, [*self.full, 42]):
            with self.subTest(kind=type(value)):
                details = self.check(json.dumps(value), 0)
                self.assertEqual(details["parsed_move_count"], 0)
                self.assertEqual(details["rejected_by"], "none")

    def test_budgets(self):
        started = time.monotonic()
        self.check_static_rejection(["mouse,leftx1000000000,1,1"], "budget:repeat")
        self.assertLess(time.monotonic() - started, 5)
        self.check_static_rejection(["mouse,alt+rightx000101,1,1"], "budget:repeat")
        self.check_static_rejection(
            ["mouse,leftx" + "9" * 5000 + ",1,1"], "budget:repeat"
        )
        self.check_static_rejection(["cursor,1,1"] * 10_001, "budget:commands")
        self.check_static_rejection(
            [";".join(["cursor,1,1"] * 10_001)], "budget:commands"
        )
        self.check_static_rejection(["mouse,left" + ",1" * 1001], "budget:coordinates")
        self.check_static_rejection(
            ["mouse,leftx100,1,1,3,1"] * 100 + ["cursor,1,1"], "budget:operations"
        )

    def test_padded_solution(self):
        count = sum(move.count(";") + 1 for move in self.full)
        details = self.check(self.full + ["cursor,1,1"] * (10_000 - count), 1)
        self.assertEqual(details["attempts_used"], 1)

    def test_budget_limits_inclusive(self):
        # 500 coordinate pairs + 95*100 + 97 + 9,903 = 20,000 operations.
        moves = (
            ["mouse,left" + ",1,1,3,1" * 250]
            + ["mouse,leftx100,1,1"] * 95
            + ["mouse,leftx97,1,1"]
            + ["mouse,left,1,1"] * 9903
        )
        answer = json.dumps(moves).encode().ljust(5_000_000, b" ")
        details = self.check(answer, 0)
        self.assertEqual(details["rejected_by"], "none")
        self.assertEqual(details["attempts_used"], 1)
        self.assertEqual(details["parsed_move_count"], 10_000)


if __name__ == "__main__":
    unittest.main()
