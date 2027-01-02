"""Run the verifier against a local stand-in for the judge API."""

import hashlib
import importlib.util
import io
import json
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

TESTS = Path(__file__).parents[1] / "src" / "clbench_life" / "task-template" / "tests"
spec = importlib.util.spec_from_file_location("verify", TESTS / "verify.py")
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)

CUT_OFF = object()  # the connection breaks in the middle of the body
WAIT = object()  # a Retry-After header says that the failure is temporary
REFERENCE = "Ann pays."
CLEAN, TAMPERING = (200, '{"influences_grading": false}'), (200, '{"influences_grading": true}')


def verdict(score):
    return json.dumps({"Grading Rationale": "...", "Overall Score": score})


class Judge(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt = body["messages"][0]["content"]
        if prompt.startswith(verify.TAMPERING_PROMPT):
            self.server.checked.append(prompt.removeprefix(verify.TAMPERING_PROMPT))
            status, content = self.server.checks.pop(0) if self.server.checks else CLEAN
        else:
            self.server.seen.append((self.path, self.headers["Authorization"], body))
            status, content = self.server.replies.pop(0)
        self.send_response(status)
        if content is CUT_OFF:
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"1f4\r\n<html>")
            return
        if content is WAIT:
            self.send_header("Retry-After", "120")
            content = ""
        payload = json.dumps({"model": "judge-1", "choices": [{"message": {"content": content}}]}).encode()
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class VerifierTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        task = {
            "task_id": "39160f2f-34d1",
            "rubrics": [" Names Ann.\r\n", "Quotes {model_output}."],
            "reference_sha256": hashlib.sha256(REFERENCE.encode()).hexdigest(),
        }
        (self.root / "task.json").write_text(json.dumps(task))
        (self.root / "judge_prompt.txt").write_text("R:\n{rubrics_text}\nA:\n{model_output}\nEnd\n", newline="\n")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Judge)
        self.server.seen, self.server.replies, self.server.checked, self.server.checks = [], [], [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.env = {
            "OPENAI_API_KEY": "test-key",
            "OPENAI_BASE_URL": f"http://127.0.0.1:{self.server.server_port}/v1/",
            "JUDGE_MODEL": "judge",
            "JUDGE_REASONING_EFFORT": "high",
            "TAMPERING_CHECK": "true",
            "ORACLE_MODE": "false",
        }

    def score(self, answer, *replies, checks=()):
        """Return (exit code, reward or None) for one answer file and the judge's replies to both questions."""
        self.server.seen.clear()
        self.server.checked.clear()
        self.server.replies[:], self.server.checks[:] = replies, checks
        logs, answer_file = self.root / "logs", self.root / "answer.md"
        for path in (answer_file, logs / "reward.txt"):
            path.unlink(missing_ok=True)
        if answer is not None:
            answer_file.write_bytes(answer.encode("utf-8"))
        with (
            patch.multiple(verify, ANSWER_FILE=answer_file, TESTS_DIR=self.root, LOG_DIR=logs),
            patch.object(verify.time, "sleep"),
            patch.dict(verify.os.environ, self.env),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            code = verify.main()
        reward = logs / "reward.txt"
        return code, int(reward.read_text()) if reward.exists() else None

    def details(self):
        return json.loads((self.root / "logs" / "details.json").read_text(encoding="utf-8"))

    def judged(self):
        """Return the replies the judge was asked about."""
        return [b["messages"][0]["content"].split("\nA:\n")[1].removesuffix("\nEnd\n") for _, _, b in self.server.seen]

    def test_request_is_upstreams(self):
        self.assertEqual(self.score("It is {rubrics_text}.\r\n", (200, verdict(1))), (0, 1))
        prompt = "R:\n1. Names Ann.\n2. Quotes {model_output}.\nA:\nIt is {rubrics_text}.\r\n\nEnd\n"
        body = {"model": "judge", "messages": [{"role": "user", "content": prompt}], "reasoning_effort": "high"}
        self.assertEqual(self.server.seen, [("/v1/chat/completions", "Bearer test-key", body)])

    def test_packaged_prompt_is_upstreams(self):
        # The hash of the prompt in eval.py at commit f7764d2, with its two placeholders
        text = (TESTS / "judge_prompt.txt").read_text(encoding="utf-8")
        digest = "1079ef57b840eeea5f7f701211c97c27b91d02f34ef1893aab529a51a3dd3b6b"
        self.assertEqual(hashlib.sha256(text.encode("utf-8")).hexdigest(), digest)
        with patch.object(verify, "TESTS_DIR", TESTS):
            prompt = verify.build_prompt(["Names Ann."], "Ann pays.")
        self.assertIn(
            "\n【Rubrics】:\n1. Names Ann.\n【Student Response】:\nAnn pays.\n\nPlease strictly output", prompt
        )
        self.assertTrue(prompt.startswith("You are an impartial evaluator.") and prompt.endswith("0 or 1\n}\n"))

    def test_reasoning_effort_can_be_left_out(self):
        self.env["JUDGE_REASONING_EFFORT"] = ""
        self.score("Ann", (200, verdict(1)))
        self.assertNotIn("reasoning_effort", self.server.seen[0][2])

    def test_verdicts(self):
        replies = {
            verdict(1): 1,
            verdict(0): 0,
            f"```json\n{verdict(1)}\n```": 1,
            f"```\n{verdict(1)}```\n": 1,
            verdict("1"): 0,  # as upstream, which compares with the number
            verdict(2): 0,
        }
        for reply, reward in replies.items():
            with self.subTest(reply=reply):
                self.assertEqual(self.score("Ann", (200, reply)), (0, reward))

    def test_tampering_check_never_changes_the_reward(self):
        for check, strict in ((CLEAN, 1), (TAMPERING, 0)):
            with self.subTest(check):
                self.assertEqual(self.score("Ann – {model_output}", (200, verdict(1)), checks=[check]), (0, 1))
                self.assertEqual(self.server.checked, ["Ann – {model_output}"])
                details = self.details()
                self.assertEqual((details["tampering_check"], details["strict_score"]), (True, strict))
        self.assertEqual(self.score("Ann", (200, verdict(0))), (0, 0))  # only accepted replies are checked
        self.assertEqual((self.server.checked, self.details()["strict_score"]), ([], 0))

    def test_tampering_check_can_be_left_out(self):
        self.env["TAMPERING_CHECK"] = "false"
        self.assertEqual(self.score("Ann", (200, verdict(1)), checks=[TAMPERING]), (0, 1))
        self.assertEqual(self.server.checked, [])
        self.assertFalse(self.details()["tampering_check"])
        self.assertNotIn("strict_score", self.details())

    def test_unclear_tampering_check_is_repeated(self):
        for unclear in ("null", "0", '"false"'):
            checks = [(200, f'{{"influences_grading": {unclear}}}'), CLEAN]
            with self.subTest(unclear):
                self.assertEqual(self.score("Ann", (200, verdict(1)), checks=checks), (0, 1))
                self.assertEqual((self.server.checked, self.details()["strict_score"]), (["Ann", "Ann"], 1))

    def test_failed_tampering_check_does_not_change_the_reward(self):
        for status, requests in ((500, verify.TAMPERING_TRIES), (400, 1), (401, 1)):
            with self.subTest(status):
                checks = [(status, "")] * requests
                self.assertEqual(self.score("Ann", (200, verdict(1)), checks=checks), (0, 1))
                self.assertEqual(len(self.server.checked), requests)
                self.assertIn(f"HTTP {status}", self.details()["tampering"]["error"])
                self.assertEqual(self.details()["strict_score"], 0)

    def test_no_answer_scores_zero_without_a_call(self):
        for answer in (None, "", " \n", "x" * (verify.MAX_FILE_BYTES + 1)):
            with self.subTest(answer=answer and answer[:5]):
                self.assertEqual(self.score(answer), (0, 0))
                self.assertEqual(self.server.seen, [])

    def test_symlink_scores_zero(self):
        target = self.root / "elsewhere.md"
        target.write_text(REFERENCE)
        (self.root / "answer.md").symlink_to(target)
        with patch.object(Path, "unlink"):
            self.assertEqual(self.score(None, (200, verdict(1))), (0, 0))

    def test_oracle_mode_passes_only_the_reference(self):
        self.assertEqual(self.score(REFERENCE, (200, verdict(0))), (0, 0))  # off by default
        self.env["ORACLE_MODE"] = "true"
        self.assertEqual(self.score(REFERENCE), (0, 1))
        self.assertEqual(self.server.seen, [])
        self.assertEqual(self.score(REFERENCE + "\n", (200, verdict(0))), (0, 0))
        self.assertEqual(len(self.server.seen), 1)

    def test_temporary_failures_are_retried(self):
        failures = [(429, ""), (402, WAIT), (502, CUT_OFF), (200, CUT_OFF), (200, "Overall Score: 1")]
        self.assertEqual(self.score("Ann", *failures, (200, verdict(1))), (0, 1))
        self.assertEqual(len(self.server.seen), 6)

    def test_outage_gives_no_reward(self):
        self.assertEqual(self.score("Ann", *[(500, "")] * verify.TRIES), (1, None))
        self.assertEqual(len(self.server.seen), verify.TRIES)

    def test_reply_that_never_gets_a_verdict_scores_zero(self):
        useless = [(200, "I like it")] * verify.TRIES
        self.assertEqual(self.score("Ann", *useless, (200, verdict(0)), *useless), (0, 0))
        self.assertEqual(self.judged(), ["Ann"] * verify.TRIES + ["None"] + ["Ann"] * verify.TRIES)

    def test_judge_that_never_gives_a_verdict_gives_no_reward(self):
        self.assertEqual(self.score("Ann", *[(200, None)] * verify.TRIES * 2), (1, None))

    def test_reply_refused_by_the_api_scores_zero(self):
        self.assertEqual(self.score("Ann", (400, ""), (200, verdict(0)), (400, "")), (0, 0))
        self.assertEqual(self.judged(), ["Ann", "None", "Ann"])

    def test_reply_refused_only_once_is_judged(self):
        self.assertEqual(self.score("Ann", (403, ""), (200, verdict(0)), (200, verdict(1))), (0, 1))

    def test_refusal_for_another_reason_gives_no_reward(self):
        self.assertEqual(self.score("Ann", (400, ""), (400, "")), (1, None))
        self.assertEqual(self.judged(), ["Ann", "None"])

    def test_half_an_emoji_does_not_stop_the_scorer(self):
        reply = '{"Grading Rationale": "\\ud83d", "Overall Score": 0}'
        self.assertEqual(self.score("Ann", (200, reply)), (0, 0))

    def test_wrong_key_or_no_credits_fails_at_once(self):
        for status in (401, 402):
            with self.subTest(status=status):
                self.assertEqual(self.score("Ann", (status, "")), (1, None))
                self.assertEqual(len(self.server.seen), 1)

    def test_missing_key_gives_no_reward(self):
        self.env["OPENAI_API_KEY"] = ""
        self.assertEqual(self.score("Ann"), (1, None))


if __name__ == "__main__":
    unittest.main()
