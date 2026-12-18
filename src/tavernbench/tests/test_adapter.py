"""Offline tests for the TavernBench adapter (no network, no Docker).

Run from src/tavernbench:  uv run python -m unittest discover -s tests -v
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from tavernbench.adapter import (
    PARITY_TASK_IDS,
    SPLITS,
    TEMPLATE_DIR,
    TavernBenchAdapter,
    TavernBenchTask,
    oracle_answer,
    sanitize_task_id,
)

_spec = importlib.util.spec_from_file_location(
    "tavernbench_score", TEMPLATE_DIR / "tests" / "score.py"
)
score = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(score)

# One synthetic label per scoring rule, shaped like the released labels.
LABELS = [
    {"id": "X1-000", "scoring": "exact", "answer": "win"},
    {"id": "X1-001", "scoring": "exact", "answer": [2, 0, 1]},
    {"id": "X2-000", "scoring": "set", "answer": ["B", "D", "F"]},
    {
        "id": "X3-000",
        "scoring": "brier",
        "answer": {"win": 0.75, "tie": 0.2, "loss": 0.05},
    },
    {"id": "X4-000", "scoring": "numeric_rel", "answer": 5.8, "tol": 0.25},
    {"id": "X5-000", "scoring": "numeric_abs", "answer": 0.77, "tol": 0.15},
    {
        "id": "X6-000",
        "scoring": "value_map",
        "answer": 0.69,
        "tol": 0.03,
        "values": {"": 0.2, "0,2": 0.69, "2,0": 0.67},
    },
    {
        "id": "X7-000",
        "scoring": "value_map_str",
        "answer": 0.27,
        "tol": 0.03,
        "values": {"ABC": 0.1, "BAC": 0.27},
    },
    {
        "id": "X8-000",
        "scoring": "value_json",
        "answer": 0.47,
        "tol": 0.03,
        "values": {"0": 0.1, "3": 0.47, "4": 0.45},
    },
]

WRONG = {
    "X1-000": {"answer": "loss"},
    "X1-001": {"answer": [0, 1, 2]},
    "X2-000": {"answer": ["B", "D"]},
    "X3-000": {"win": 0.0, "tie": 0.0, "loss": 1.0},
    "X4-000": {"answer": 50},
    "X5-000": {"answer": 0.1},
    "X6-000": {"answer": []},
    "X7-000": {"answer": "ABC"},
    "X8-000": {"answer": 0},
}


def strict_json(text: str):
    """Parse as strict JSON: Python's parser alone also accepts NaN and Infinity."""

    def reject(constant: str):
        raise ValueError(f"not JSON: {constant}")

    return json.loads(text, parse_constant=reject)


class ScoringTests(unittest.TestCase):
    def test_oracle_answer_is_correct_for_every_rule(self):
        for label in LABELS:
            with self.subTest(label["id"]):
                correct, graded = score.score_item(label, oracle_answer(label))
                self.assertEqual(correct, 1)
                self.assertAlmostEqual(graded, 1.0)

    def test_wrong_answers_are_rejected(self):
        for label in LABELS:
            with self.subTest(label["id"]):
                self.assertEqual(score.score_item(label, WRONG[label["id"]])[0], 0)

    def test_options_within_tolerance_are_correct(self):
        label = next(item for item in LABELS if item["id"] == "X8-000")
        self.assertEqual(score.score_item(label, {"answer": 4})[0], 1)

    def test_answer_types_are_not_coerced(self):
        label = next(item for item in LABELS if item["id"] == "X8-000")
        self.assertEqual(score.score_item(label, {"answer": "3"}), (0, 0.0))

    def test_parse(self):
        self.assertEqual(
            score.parse('```json\n{"answer": "win"}\n```'), {"answer": "win"}
        )
        self.assertEqual(score.parse('The answer is {"answer": 3}.'), {"answer": 3})
        self.assertIsNone(score.parse("I think B."))
        self.assertIsNone(score.parse("{not json}"))
        self.assertEqual(score.score_item(LABELS[0], None), (0, 0.0))

    def test_quirks_inherited_from_upstream(self):
        """Documented in the README's Notes & Caveats; kept as upstream scores them."""
        by_id = {label["id"]: label for label in LABELS}
        # value_json looks up json.dumps(answer): 3.0 is not the key "3".
        self.assertEqual(score.score_item(by_id["X8-000"], {"answer": 3.0})[0], 0)
        # exact compares with ==, so 1.0 equals 1 and true equals 1.
        exact_number = {"id": "X9-000", "scoring": "exact", "answer": 1}
        self.assertEqual(score.score_item(exact_number, {"answer": 1.0})[0], 1)
        self.assertEqual(score.score_item(exact_number, {"answer": True})[0], 1)
        # set iterates over its answer, so the string "BDF" is {"B", "D", "F"}.
        self.assertEqual(score.score_item(by_id["X2-000"], {"answer": "BDF"})[0], 1)


class ExitStatusTests(unittest.TestCase):
    """score.py exits 0 (correct), 1 (wrong, whatever the answer) or 2 (grader failed);
    test.sh writes a reward only for 0 and 1."""

    @staticmethod
    def score_dir(tmp: Path, details: Path | None = None) -> tuple[int, dict | None]:
        """Run score.py on tmp/answer.json and tmp/label.json; return the exit
        status and the score record, if one was written."""
        details = details or tmp / "score.json"
        run = subprocess.run(
            [sys.executable, str(TEMPLATE_DIR / "tests" / "score.py"),
             "--answer", str(tmp / "answer.json"), "--label", str(tmp / "label.json"),
             "--details", str(details)],
            capture_output=True, text=True, timeout=60,
        )
        record = strict_json(details.read_text()) if details.is_file() else None
        return run.returncode, record

    def run_score_record(self, label_text: str, answer_text: str | None) -> tuple[int, dict | None]:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "label.json").write_text(label_text)
            if answer_text is not None:
                (tmp / "answer.json").write_text(answer_text)
            return self.score_dir(tmp)

    def run_score(self, label_text: str, answer_text: str | None) -> int:
        return self.run_score_record(label_text, answer_text)[0]

    def test_answers_exit_0_or_1(self):
        label = json.dumps(LABELS[4])  # numeric_rel
        self.assertEqual(self.run_score(label, json.dumps(oracle_answer(LABELS[4]))), 0)
        self.assertEqual(self.run_score(label, json.dumps(WRONG["X4-000"])), 1)
        self.assertEqual(self.run_score(label, None), 1)  # no answer file
        self.assertEqual(self.run_score(label, "no json here"), 1)
        # An answer that makes the scoring fail is still the answer's fault.
        self.assertEqual(self.run_score(label, '{"answer": ' + "9" * 5000 + "}"), 1)
        self.assertEqual(self.run_score(label, '{"answer": 1e999}'), 1)

    def test_answer_text_never_withholds_the_score(self):
        """Whatever the answer holds, the record is written and the score stands."""
        label = json.dumps(LABELS[2])  # set: B, D, F
        # A lone surrogate escape parses to a string that UTF-8 cannot encode.
        code, record = self.run_score_record(label, '{"answer": ["\\ud800"]}')
        self.assertEqual((code, record["correct"]), (1, 0))
        self.assertEqual(record["answer"], {"answer": ["\ud800"]})
        code, record = self.run_score_record(
            label, '{"answer": ["B", "D", "F"], "note": "\\ud800"}'
        )
        self.assertEqual((code, record["correct"]), (0, 1))
        # Nested deeper than the parser allows, in a field the rule ignores.
        deep = "[" * 30000 + "]" * 30000
        code, record = self.run_score_record(
            label, '{"answer": ["B", "D", "F"], "note": ' + deep + "}"
        )
        self.assertIn(code, (0, 1))
        self.assertEqual(code, 1 - record["correct"])

    def test_record_leaves_out_an_answer_it_cannot_serialize(self):
        deep: list = []
        for _ in range(200_000):
            deep = [deep]
        line = score.record_json({"id": "X2-000", "correct": 1, "answer": deep})
        self.assertTrue(line.isascii())
        record = strict_json(line)
        self.assertEqual(record["correct"], 1)
        self.assertIsNone(record["answer"])
        self.assertIn("RecursionError", record["answer_not_recorded"])

    def test_record_is_strict_json_with_non_finite_numbers(self):
        """1e999, NaN and Infinity parse in Python but are not JSON: the record
        leaves such an answer out, and the score stands."""
        label = json.dumps(LABELS[0])  # exact: "win"
        for extra in ("1e999", "-1e999", "NaN", "Infinity", "-Infinity"):
            with self.subTest(extra):
                code, record = self.run_score_record(
                    label, '{"answer": "win", "extra": ' + extra + "}"
                )
                self.assertEqual((code, record["correct"]), (0, 1))
                self.assertIsNone(record["answer"])
                self.assertIn("ValueError", record["answer_not_recorded"])
        code, record = self.run_score_record(json.dumps(LABELS[4]), '{"answer": 1e999}')
        self.assertEqual((code, record["correct"], record["score"]), (1, 0, 0.0))

    def test_oversized_answer_scores_0_unparsed(self):
        label = json.dumps(LABELS[2])

        def padded(size: int) -> str:  # a correct answer, padded to size bytes
            head = '{"answer": ["B", "D", "F"], "note": "'
            return head + "x" * (size - len(head) - 2) + '"}'

        self.assertEqual(self.run_score(label, padded(score.MAX_ANSWER_BYTES)), 0)
        code, record = self.run_score_record(label, padded(score.MAX_ANSWER_BYTES + 1))
        self.assertEqual((code, record["correct"]), (1, 0))
        self.assertIn("larger than", record["status"])

    def test_answer_path_that_is_not_a_file_scores_0(self):
        for make in (os.mkfifo, os.mkdir):  # a pipe would otherwise block the read
            with self.subTest(make.__name__), tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                (tmp / "label.json").write_text(json.dumps(LABELS[2]))
                make(tmp / "answer.json")
                code, record = self.score_dir(tmp)
                self.assertEqual((code, record["correct"]), (1, 0))

    def test_grader_failures_exit_2(self):
        label = json.dumps(LABELS[0])
        answer = json.dumps(oracle_answer(LABELS[0]))
        self.assertEqual(self.run_score(label[:-1], answer), 2)  # truncated by one byte
        self.assertEqual(self.run_score("[]", answer), 2)
        self.assertEqual(self.run_score(json.dumps({"scoring": "bogus", "answer": 1}), answer), 2)
        self.assertEqual(self.run_score(json.dumps({"scoring": "value_json", "answer": 1}), answer), 2)
        # The record cannot be saved: a file stands where its directory should be.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "label.json").write_text(label)
            (tmp / "answer.json").write_text(answer)
            (tmp / "logs").write_text("")
            self.assertEqual(self.score_dir(tmp, details=tmp / "logs" / "score.json")[0], 2)

    def test_test_sh_writes_a_reward_only_for_a_score(self):
        script = (TEMPLATE_DIR / "tests" / "test.sh").read_text()
        for exit_status, reward in ((0, "1"), (1, "0"), (2, None), (127, None)):
            with self.subTest(exit_status=exit_status), tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                fake = tmp / "fake_score.py"
                fake.write_text(f"import sys\nsys.exit({exit_status})\n")
                body = script.replace("/logs/verifier", str(tmp / "verifier"))
                body = body.replace("python3 /tests/score.py", f"{sys.executable} {fake}")
                run = subprocess.run(["bash", "-c", body], capture_output=True, text=True)
                reward_file = tmp / "verifier" / "reward.txt"
                if reward is None:
                    self.assertFalse(reward_file.exists())
                    self.assertNotEqual(run.returncode, 0)
                else:
                    self.assertEqual(reward_file.read_text().strip(), reward)
                    self.assertEqual(run.returncode, 0)


class AdapterTests(unittest.TestCase):
    def test_sanitize_task_id(self):
        self.assertEqual(sanitize_task_id("R1-000"), "r1-000")
        self.assertEqual(sanitize_task_id("N2 / 026"), "n2-026")
        with self.assertRaises(ValueError):
            sanitize_task_id("--")

    def test_write_task(self):
        prompt = {
            "id": "X2-000",
            "system": "You are an expert player. Answer with a single JSON object.",
            "prompt": '## Question\nWhich actions are legal?\n\n## Answer format\n{"answer": [letters]} {prompt} {task_name}',
            "answer_format": '{"answer": [letters]}',
            "scenario": "X2",
            "category": "rules",
            "max_output_tokens": 80,
        }
        label = LABELS[2]
        task = TavernBenchTask(prompt=prompt, label=label)

        with tempfile.TemporaryDirectory() as tmp:
            task_dir = Path(tmp) / task.task_id
            TavernBenchAdapter(Path(tmp))._write_task(task, task_dir)

            for relative in (
                "task.toml",
                "instruction.md",
                "environment/Dockerfile",
                "solution/solve.sh",
                "tests/test.sh",
                "tests/score.py",
                "tests/label.json",
            ):
                self.assertTrue((task_dir / relative).is_file(), relative)

            toml_text = (task_dir / "task.toml").read_text()
            self.assertIn('name = "mcg-nju/tavernbench__x2-000"', toml_text)
            self.assertIn('scenario = "X2"', toml_text)
            self.assertNotIn("{task_name}", toml_text)
            # Grading runs in its own container and only the answer file goes there;
            # the agent may reach only its model's API.
            config = tomllib.loads(toml_text)
            self.assertEqual(config["artifacts"], ["/app/answer.json"])
            self.assertEqual(config["verifier"]["environment_mode"], "separate")
            self.assertEqual(config["agent"]["network_mode"], "allowlist")
            self.assertEqual(config["agent"]["allowed_hosts"], [])

            instruction = (task_dir / "instruction.md").read_text()
            self.assertTrue(instruction.startswith(prompt["system"]))
            # Braces and placeholder-like text inside the prompt survive untouched.
            self.assertIn(prompt["prompt"], instruction)
            self.assertIn("/app/answer.json", instruction)
            # The label never appears in files the agent can see.
            self.assertNotIn('"B", "D", "F"', instruction)

            solve = (task_dir / "solution" / "solve.sh").read_text()
            answer_line = solve.split("<<'TAVERNBENCH_ANSWER'\n")[1].split(
                "\nTAVERNBENCH_ANSWER"
            )[0]
            self.assertEqual(score.score_item(label, json.loads(answer_line))[0], 1)

            self.assertEqual(
                json.loads((task_dir / "tests" / "label.json").read_text()), label
            )

    def test_parity_split_is_a_fixed_subset_of_eval(self):
        self.assertIn("parity", SPLITS)
        self.assertEqual(len(PARITY_TASK_IDS), 30)
        self.assertEqual(len(set(PARITY_TASK_IDS)), 30)

        # Fake eval files: every parity id plus two others, in upstream order.
        ids = ["A1-000", *PARITY_TASK_IDS, "Z9-000"]
        with tempfile.TemporaryDirectory() as tmp:
            prompts, labels = Path(tmp) / "prompts.jsonl", Path(tmp) / "labels.jsonl"
            prompts.write_text("".join(json.dumps({"id": i}) + "\n" for i in ids))
            labels.write_text(
                "".join(json.dumps({"id": i, "scoring": "exact", "answer": 1}) + "\n" for i in ids)
            )
            adapter = TavernBenchAdapter(Path(tmp), split="parity")
            self.assertEqual(adapter.source_split, "eval")
            adapter._source_file = lambda name: Path(tmp) / name
            self.assertEqual(
                [task.source_id for task in adapter.load_tasks()], list(PARITY_TASK_IDS)
            )

            # The parity tasks must all exist in the eval files.
            prompts.write_text("".join(json.dumps({"id": i}) + "\n" for i in ids[2:]))
            with self.assertRaises(ValueError):
                adapter.load_tasks()


if __name__ == "__main__":
    unittest.main()
