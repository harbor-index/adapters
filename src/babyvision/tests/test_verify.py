"""Run the verifier against a local stand-in for the judge API."""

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

VERIFY = Path(__file__).parents[1] / "src" / "babyvision" / "task-template" / "tests" / "verify.py"
spec = importlib.util.spec_from_file_location("verify", VERIFY)
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)

CUT_OFF = object()  # the connection breaks in the middle of the body
WAIT = object()  # a Retry-After header says that the failure is temporary


class Judge(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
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


class ExtractionTest(unittest.TestCase):
    def test_rule(self):
        cases = {
            "\\boxed{A}": "A",
            "So \\boxed{A}, no, \\boxed{(4,7)}.\n": "(4,7)",
            "\\boxed{\\text{AN APPLE}}": "\\text{AN APPLE}",
            "\\boxed{}": "",
            "<|begin_of_box|> 12 <|end_of_box|>": "12",
            "A": None,
            "\\boxed{A": None,
            "": None,
            "\x08oxed{A}": "A",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(verify.extract_answer(text), expected)

    def test_unclosed_box_does_not_hide_the_answer(self):
        text = "\\boxed{(4,7)} because \\boxed{\\sqrt{" + "\\frac{1}{2} + " * 40
        with patch.object(verify, "EXTRACT_SEC", 5):
            self.assertEqual(verify.extract_answer(text), "(4,7)")


class VerifierTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "task.json").write_text(json.dumps({"task_id": 445, "question": "Where?", "answer": "(4,7)"}))
        (self.root / "judge_prompt.txt").write_text("Q {question}\nR {groundtruth}\nA {modeloutput}\n", newline="\n")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Judge)
        self.server.seen, self.server.replies = [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.env = {
            "OPENAI_API_KEY": "test-key",
            "OPENAI_BASE_URL": f"http://127.0.0.1:{self.server.server_port}/v1/",
            "JUDGE_MODEL": "judge",
            "RECHECK": "true",
        }

    def score(self, answer, *replies):
        """Return (exit code, reward or None) for one answer file and the judge's replies."""
        self.server.seen.clear()
        self.server.replies[:] = replies
        logs, answer_file = self.root / "logs", self.root / "answer.txt"
        for path in (answer_file, logs / "reward.txt"):
            path.unlink(missing_ok=True)
        if answer is not None:
            answer_file.write_text(answer, encoding="utf-8")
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
        """Return the answers the judge was asked about."""
        return [body["messages"][0]["content"].split("\nA ")[1].strip() for _, _, body in self.server.seen]

    def test_request_is_upstreams(self):
        self.assertEqual(self.score("\\boxed{(4, 7)}", (200, "True")), (0, 1))
        prompt = "Q Where?\nR (4,7)\nA (4, 7)\n"
        body = {"model": "judge", "messages": [{"role": "user", "content": prompt}]}
        self.assertEqual(self.server.seen, [("/v1/chat/completions", "Bearer test-key", body)])

    def test_verdicts(self):
        verdicts = {"True": 1, " true.\n": 1, "It is True": 1, "Not true": 1, "False": 0, "I can't tell": 0}
        for reply, reward in verdicts.items():
            with self.subTest(reply=reply):
                self.assertEqual(self.score("\\boxed{(4,7)}", (200, reply)), (0, reward))

    def test_no_answer_scores_zero_without_a_call(self):
        for answer in (None, "", "(4,7)"):
            with self.subTest(answer=answer):
                self.assertEqual(self.score(answer), (0, 0))
                self.assertEqual(self.server.seen, [])

    def test_hostile_files_score_zero(self):
        cases = {
            "seconds": "\\boxed{" + "{{a}}" * 20_000,
            "characters": "\\boxed{" + "1" * (verify.MAX_ANSWER_CHARS + 1) + "}",
            "bytes": "x" * verify.MAX_FILE_BYTES + "\\boxed{(4,7)}",
        }
        with patch.object(verify, "EXTRACT_SEC", 1):
            for limit, text in cases.items():
                with self.subTest(limit):
                    self.assertEqual(self.score(text), (0, 0))
                    self.assertEqual(self.server.seen, [])
                    self.assertIn(limit, self.details()["note"])

    def test_symlink_scores_zero(self):
        target = self.root / "elsewhere.txt"
        target.write_text("\\boxed{(4,7)}")
        (self.root / "answer.txt").symlink_to(target)
        with patch.object(Path, "unlink"):
            self.assertEqual(self.score(None, (200, "True")), (0, 0))

    def test_braces_in_the_answer_are_kept(self):
        self.score("\\boxed{\\text{(4,7)}}", (200, "False"))
        self.assertEqual(self.judged(), ["\\text{(4,7)}"])

    def test_second_question_never_changes_the_reward(self):
        for reply, strict in (("True", 1), ("False", 0)):
            with self.subTest(reply):
                self.assertEqual(self.score("\\boxed{same as R}", (200, "True"), (200, reply)), (0, 1))
                second = self.server.seen[1][2]["messages"][0]["content"]
                self.assertTrue(second.endswith("Question: Where?\nFirst reply: (4,7)\nSecond reply: same as R"))
                details = self.details()
                self.assertEqual((details["recheck_enabled"], details["strict_score"]), (True, strict))

    def test_second_question_is_only_asked_about_accepted_answers_in_other_words(self):
        for answer, reply, reward in (("( 4, 7 )", "True", 1), ("(1,1)", "False", 0)):
            with self.subTest(answer):
                self.assertEqual(self.score(f"\\boxed{{{answer}}}", (200, reply)), (0, reward))
                self.assertEqual((self.judged(), self.details()["strict_score"]), ([answer], reward))

    def test_recheck_can_be_left_out(self):
        self.env["RECHECK"] = "false"
        self.assertEqual(self.score("\\boxed{same as R}", (200, "True")), (0, 1))
        self.assertEqual(self.judged(), ["same as R"])
        self.assertFalse(self.details()["recheck_enabled"])
        self.assertNotIn("strict_score", self.details())

    def test_failed_recheck_does_not_change_the_reward(self):
        for status, requests in ((500, verify.RECHECK_TRIES), (400, 1), (401, 1)):
            with self.subTest(status):
                replies = [(200, "True"), *[(status, "")] * requests]
                self.assertEqual(self.score("\\boxed{row 4, column 7}", *replies), (0, 1))
                self.assertEqual(len(self.server.seen), 1 + requests)
                self.assertIn(f"HTTP {status}", self.details()["recheck"]["error"])
                self.assertEqual(self.details()["strict_score"], 0)

    def test_temporary_failures_are_retried(self):
        failures = [(429, ""), (402, WAIT), (502, CUT_OFF), (200, CUT_OFF), (200, None)]
        self.assertEqual(self.score("\\boxed{(4,7)}", *failures, (200, "True")), (0, 1))
        self.assertEqual(len(self.server.seen), 6)

    def test_outage_gives_no_reward(self):
        self.assertEqual(self.score("\\boxed{(4,7)}", *[(500, "")] * verify.TRIES), (1, None))
        self.assertEqual(len(self.server.seen), verify.TRIES)

    def test_judge_that_never_says_anything_scores_zero(self):
        self.assertEqual(self.score("\\boxed{(4,7)}", *[(200, None)] * verify.TRIES), (0, 0))
        self.assertEqual(len(self.server.seen), verify.TRIES)

    def test_answer_refused_by_the_api_scores_zero(self):
        self.assertEqual(self.score("\\boxed{(4,7)}", (400, ""), (200, "False"), (400, "")), (0, 0))
        self.assertEqual(self.judged(), ["(4,7)", "None", "(4,7)"])

    def test_answer_refused_only_once_is_judged(self):
        self.assertEqual(self.score("\\boxed{(4,7)}", (403, ""), (200, "False"), (200, "True")), (0, 1))

    def test_refusal_for_another_reason_gives_no_reward(self):
        self.assertEqual(self.score("\\boxed{(4,7)}", (400, ""), (400, "")), (1, None))
        self.assertEqual(self.judged(), ["(4,7)", "None"])

    def test_wrong_key_or_no_credits_fails_at_once(self):
        for status in (401, 402):
            with self.subTest(status=status):
                self.assertEqual(self.score("\\boxed{(4,7)}", (status, "")), (1, None))
                self.assertEqual(len(self.server.seen), 1)

    def test_missing_key_gives_no_reward(self):
        self.env["OPENAI_API_KEY"] = ""
        self.assertEqual(self.score("\\boxed{(4,7)}"), (1, None))


if __name__ == "__main__":
    unittest.main()
