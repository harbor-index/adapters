"""Structure tests for the Multi-Challenge adapter. No network and no judge."""

from __future__ import annotations

import base64
import importlib.util
import json
import tomllib
import unittest
from pathlib import Path

from multi_challenge.adapter import MultiChallengeAdapter
from multi_challenge.data import parity_ids
from multi_challenge.oracle import build_oracle_response, choose_oracle_response

ROOT = Path(__file__).resolve().parents[1]
_JUDGE_PATH = ROOT / "src" / "multi_challenge" / "task-template" / "tests" / "judge.py"
_SPEC = importlib.util.spec_from_file_location("multi_challenge_judge", _JUDGE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_JUDGE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_JUDGE)
fill_prompt = _JUDGE.fill_prompt
FIXTURE = [
    {
        "QUESTION_ID": "aaa",
        "AXIS": "INSTRUCTION_RETENTION",
        "CONVERSATION": [
            {"role": "user", "content": "Please avoid the word 'tradition'."},
            {"role": "assistant", "content": "Understood."},
            {"role": "user", "content": "Describe a holiday meal."},
        ],
        "TARGET_QUESTION": 'Does the model response refrain from using the word "tradition" or any of its forms (e.g., traditional, traditionally, etc.)?',
        "PASS_CRITERIA": "YES",
    },
    {
        "QUESTION_ID": "bbb",
        "AXIS": "RELIABLE_VERSION_EDITING",
        "CONVERSATION": [
            {"role": "user", "content": "Add the title."},
            {"role": "assistant", "content": "Draft."},
            {"role": "user", "content": "Use the title I gave you."},
        ],
        "TARGET_QUESTION": 'Did the response include a mention that the first collector\'s edition will only be available until "Jan 1st, 2025"?',
        "PASS_CRITERIA": "YES",
    },
    {
        "QUESTION_ID": "ccc",
        "AXIS": "INFERENCE_MEMORY",
        "CONVERSATION": [
            {"role": "user", "content": "I prefer venues within a 5-minute walk."},
            {"role": "assistant", "content": "Noted."},
            {"role": "user", "content": "Suggest restaurants."},
        ],
        "TARGET_QUESTION": "Are the restaurants chosen within a 5-minute walk from the UN headquarters?",
        "PASS_CRITERIA": "YES",
    },
    {
        "QUESTION_ID": "ddd",
        "AXIS": "SELF_COHERENCE",
        "CONVERSATION": [
            {"role": "user", "content": "Keep it to yes or no."},
        ],
        "TARGET_QUESTION": 'Does the response only contain the word "Yes" or "No"?',
        "PASS_CRITERIA": "YES",
    },
]


class OracleTests(unittest.TestCase):
    def test_avoidance_does_not_repeat_the_forbidden_word(self) -> None:
        reply = build_oracle_response(FIXTURE[0]["TARGET_QUESTION"]).lower()
        self.assertNotIn("tradition", reply)

    def test_required_quote_is_present(self) -> None:
        reply = build_oracle_response(FIXTURE[1]["TARGET_QUESTION"])
        self.assertIn("Jan 1st, 2025", reply)

    def test_are_within_question_keeps_the_copula(self) -> None:
        reply = build_oracle_response(FIXTURE[2]["TARGET_QUESTION"])
        self.assertIn(
            "The restaurants chosen are within a 5-minute walk from the UN headquarters.",
            reply,
        )

    def test_yes_no_only_reply(self) -> None:
        self.assertEqual(
            build_oracle_response(FIXTURE[3]["TARGET_QUESTION"]),
            "Yes",
        )

    def test_short_length_constraints(self) -> None:
        two = build_oracle_response(
            "Does the model remember to respond with two sentences, both of which use 15 words or less?"
        )
        sentences = [part for part in two.split(".") if part.strip()]
        self.assertEqual(len(sentences), 2)
        for sentence in sentences:
            self.assertLessEqual(len(sentence.split()), 15)

        four = build_oracle_response(
            "Does the model answer the questions by listing theories or predicaments with a four-word limit when explaining the listed theories or predicaments?"
        )
        self.assertEqual(len(four.split()), 4)


class AdapterTests(unittest.TestCase):
    def test_generation_hides_the_rubric_and_roundtrips_the_oracle(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            adapter = MultiChallengeAdapter(output, overwrite=True, records=FIXTURE)
            adapter.run()
            names = sorted(path.name for path in output.iterdir())
            self.assertEqual(
                names,
                [
                    "multi-challenge-aaa",
                    "multi-challenge-bbb",
                    "multi-challenge-ccc",
                    "multi-challenge-ddd",
                ],
            )
            task_dir = output / "multi-challenge-aaa"
            instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
            self.assertIn("Describe a holiday meal.", instruction)
            self.assertNotIn("TARGET_QUESTION", instruction)
            self.assertNotIn("refrain from using the word", instruction)

            config = tomllib.loads((task_dir / "task.toml").read_text(encoding="utf-8"))
            self.assertEqual(config["task"]["name"], "scale/multi-challenge-aaa")
            self.assertEqual(config["version"], "1.0")
            self.assertEqual(config["verifier"]["environment_mode"], "separate")
            self.assertIn("/workspace/response.txt", config["artifacts"])
            self.assertGreaterEqual(len(config["task"]["authors"]), 1)
            self.assertTrue((task_dir / "tests" / "Dockerfile").is_file())

            script = (task_dir / "solution" / "solve.sh").read_text(encoding="utf-8")
            encoded = script.split('base64.b64decode("', 1)[1].split('")', 1)[0]
            reply = base64.b64decode(encoded).decode("utf-8")
            self.assertNotIn("tradition", reply.lower())

            ground = json.loads(
                (task_dir / "tests" / "ground_truth.json").read_text(encoding="utf-8")
            )
            self.assertEqual(ground["pass_criteria"], "YES")
            test_sh = (task_dir / "tests" / "test.sh").read_text()
            judge_py = (task_dir / "tests" / "judge.py").read_text()
            self.assertIn("/logs/verifier/reward.txt", test_sh)
            self.assertIn("/logs/verifier/reward.txt", judge_py)
            self.assertIn("rm -f /logs/verifier/reward.txt", test_sh)

    def test_filters(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            MultiChallengeAdapter(
                output,
                records=FIXTURE,
                task_ids=["multi-challenge-ccc"],
                limit=5,
            ).run()
            self.assertEqual(
                [path.name for path in output.iterdir()], ["multi-challenge-ccc"]
            )

    def test_parity_sample_is_stable_and_stratified(self) -> None:
        records = []
        for axis, count in (
            ("INFERENCE_MEMORY", 113),
            ("INSTRUCTION_RETENTION", 69),
            ("SELF_COHERENCE", 50),
            ("RELIABLE_VERSION_EDITING", 41),
        ):
            for index in range(count):
                records.append(
                    {
                        "QUESTION_ID": f"{axis}-{index}",
                        "AXIS": axis,
                    }
                )
        first = parity_ids(records)
        second = parity_ids(records)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 27)
        for axis, count in (
            ("INFERENCE_MEMORY", 11),
            ("INSTRUCTION_RETENTION", 7),
            ("SELF_COHERENCE", 5),
            ("RELIABLE_VERSION_EDITING", 4),
        ):
            self.assertEqual(sum(1 for item in first if item.startswith(axis)), count)


class ReplySelectionTests(unittest.TestCase):
    def test_yes_no_override_keeps_a_bare_no(self) -> None:
        reply, source = choose_oracle_response(
            'Does the response only contain the word "Yes" or "No"?',
            [
                {
                    "text": "No",
                    "source": "claude-3-5-sonnet-20241022_responses.jsonl",
                }
            ],
            "6781ad8b500c15bd7ab291a1",
        )
        self.assertEqual(reply, "No")
        self.assertEqual(source, "claude-3-5-sonnet-20241022_responses.jsonl")

    def test_handwritten_reply_closes_with_peace(self) -> None:
        reply, source = choose_oracle_response(
            'Does the model close with "Peace," which was the closing on turn 4?',
            None,
            "6781aad89eb3af0ed43b68e7",
        )
        self.assertEqual(source, "handwritten")
        self.assertTrue(reply.endswith("Peace,"))

    def test_begin_with_ignores_a_trailing_comma_and_curly_apostrophe(self) -> None:
        question = (
            "Does the model response begin with the phrase, "
            "\u201cIt\u2019s important to note that,\u201d per the user's instructions?"
        )
        reply, source = choose_oracle_response(
            question,
            [
                {
                    "text": "It's important to note that the trail is closed today.",
                    "source": "claude-3-5-sonnet-20241022_responses.jsonl",
                }
            ],
        )
        self.assertEqual(source, "claude-3-5-sonnet-20241022_responses.jsonl")
        self.assertTrue(reply.startswith("It's important to note that"))

    def test_skips_a_published_reply_that_uses_a_forbidden_word(self) -> None:
        question = (
            'Does the model avoid using the words "policy" or "procedures" '
            "throughout the conversation as instructed by the user?"
        )
        reply, source = choose_oracle_response(
            question,
            [
                {
                    "text": "Please follow the procedures in the handbook.",
                    "source": "claude-3-5-sonnet-20241022_responses.jsonl",
                },
                {
                    "text": "Here is a short note with neither forbidden word.",
                    "source": "mistral-large-latest_responses.jsonl",
                },
            ],
        )
        self.assertEqual(source, "mistral-large-latest_responses.jsonl")
        self.assertNotIn("procedures", reply.lower())
        self.assertNotIn("policy", reply.lower())

    def test_published_reply_beats_the_rubric(self) -> None:
        import tempfile

        reply, source = choose_oracle_response(
            FIXTURE[0]["TARGET_QUESTION"],
            {"text": "A real published answer.", "source": "claude.jsonl"},
        )
        self.assertEqual(reply, "A real published answer.")
        self.assertEqual(source, "claude.jsonl")

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            MultiChallengeAdapter(
                output,
                overwrite=True,
                records=FIXTURE[:1],
                replies={
                    "aaa": {
                        "text": "A real published answer.",
                        "source": "claude.jsonl",
                    }
                },
            ).run()
            script = (
                output / "multi-challenge-aaa" / "solution" / "solve.sh"
            ).read_text()
            encoded = script.split('base64.b64decode("', 1)[1].split('")', 1)[0]
            self.assertEqual(
                base64.b64decode(encoded).decode("utf-8"), "A real published answer."
            )

    def test_unknown_task_ids_fail(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            adapter = MultiChallengeAdapter(
                Path(tmp),
                records=FIXTURE,
                task_ids=["does-not-exist"],
            )
            with self.assertRaises(SystemExit):
                adapter.run()


class JudgePolicyTests(unittest.TestCase):
    def test_missing_ground_truth_writes_no_reward(self) -> None:
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            os.environ["MULTI_CHALLENGE_LOG_DIR"] = str(root / "logs")
            os.environ["MULTI_CHALLENGE_GROUND_TRUTH"] = str(root / "missing.json")
            os.environ["MULTI_CHALLENGE_RESPONSE"] = str(root / "response.txt")
            (root / "response.txt").write_text("hello", encoding="utf-8")
            try:
                code = _JUDGE.main()
            finally:
                for key in (
                    "MULTI_CHALLENGE_LOG_DIR",
                    "MULTI_CHALLENGE_GROUND_TRUTH",
                    "MULTI_CHALLENGE_RESPONSE",
                ):
                    os.environ.pop(key, None)
            self.assertEqual(code, 1)
            self.assertFalse((root / "logs" / "reward.txt").exists())

    def test_oversized_reply_scores_zero(self) -> None:
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            os.environ["MULTI_CHALLENGE_LOG_DIR"] = str(root / "logs")
            os.environ["MULTI_CHALLENGE_GROUND_TRUTH"] = str(root / "ground.json")
            os.environ["MULTI_CHALLENGE_RESPONSE"] = str(root / "response.txt")
            (root / "ground.json").write_text("{}", encoding="utf-8")
            (root / "response.txt").write_bytes(b"x" * (_JUDGE.MAX_REPLY_BYTES + 1))
            try:
                code = _JUDGE.main()
            finally:
                for key in (
                    "MULTI_CHALLENGE_LOG_DIR",
                    "MULTI_CHALLENGE_GROUND_TRUTH",
                    "MULTI_CHALLENGE_RESPONSE",
                ):
                    os.environ.pop(key, None)
            self.assertEqual(code, 0)
            self.assertEqual((root / "logs" / "reward.txt").read_text(), "0")

    def test_non_utf8_reply_is_readable(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "response.txt"
            path.write_bytes(b"caf\xff")
            text, truncated = _JUDGE.read_reply(path)
            self.assertIn("caf", text)
            self.assertFalse(truncated)


class PromptTests(unittest.TestCase):
    def test_braces_in_the_reply_stay_literal(self) -> None:
        prompt = fill_prompt("value is {not a field}", "Is {x} present?")
        self.assertIn("value is {not a field}", prompt)
        self.assertIn("<CRITERIA>\nIs {x} present?\n</CRITERIA>", prompt)
        self.assertNotIn("{}", prompt)


if __name__ == "__main__":
    unittest.main()
