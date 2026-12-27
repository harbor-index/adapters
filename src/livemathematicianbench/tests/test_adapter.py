import contextlib
import io
import os
import runpy
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

import livemathematicianbench.adapter as lmb_adapter
from livemathematicianbench.main import main
from livemathematicianbench.single_turn import SYSTEM, ConfigurationError, request_for

GRADE = runpy.run_path(str(lmb_adapter.TEMPLATE / "tests/grade.py"))
UID = "2606.27329v2::alt1"
SLUG = "lmb-2606-27329v2-alt1"


def record():
    return {
        "id": UID,
        "sketch": "HIDDEN",
        "mcq": {
            "question": r"Compute \sqrt{4}.",
            "correct_choice": {"text": "two", "reason": "SECRET"},
            "choices": [{"text": x} for x in ["one", "three", "four", "five"]],
        },
    }


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "out"
        self.dest = self.out / SLUG

    def generate(self, *args):
        with (
            patch.object(lmb_adapter, "load_june", return_value=[record()]),
            patch(
                "sys.argv",
                ["livemathematicianbench", "--output-dir", str(self.out), *args],
            ),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            main()

    def test_shuffle_and_exact_transport(self):
        self.generate("--limit", "1", "--task-ids", f"{SLUG},{UID}")
        self.assertEqual(list(self.out.iterdir()), [self.dest])
        instruction = (self.dest / "instruction.md").read_text()
        request = request_for(instruction, "pinned-model")
        self.assertEqual(request["messages"][0], {"role": "system", "content": SYSTEM})
        prompt = request["messages"][1]["content"]
        self.assertTrue(prompt.endswith("Your answer:"))
        self.assertIn(r"Compute \sqrt{4}.", prompt)
        self.assertIn("B. two\n", prompt)
        for text in ["HIDDEN", "SECRET", UID, "answer.txt", "livemathematicianbench"]:
            self.assertNotIn(text, prompt)
        self.assertIn("\\boxed{B}", (self.dest / "solution/solve.sh").read_text())
        config = tomllib.loads((self.dest / "task.toml").read_text())
        self.assertEqual(config["verifier"]["env"], {"GOLD_LETTER": "B"})
        self.assertIn(
            'answer.txt "$GOLD_LETTER" >', (self.dest / "tests/test.sh").read_text()
        )
        with self.assertRaises(ConfigurationError):
            request_for(instruction + "unexpected", "pinned-model")

    def test_separate_verifier(self):
        self.generate()
        config = tomllib.loads((self.dest / "task.toml").read_text())
        self.assertEqual(config["task"]["name"], "livemathematicianbench/" + SLUG)
        self.assertEqual(len(config["task"]["authors"]), 8)
        self.assertEqual(config["verifier"]["environment_mode"], "separate")
        for env in (config["environment"], config["verifier"]["environment"]):
            self.assertEqual(env["network_mode"], "no-network")
        self.assertEqual(
            [p.name for p in (self.dest / "environment").iterdir()], ["Dockerfile"]
        )
        self.assertNotIn("COPY", (self.dest / "environment/Dockerfile").read_text())
        self.assertIn(
            "COPY grade.py test.sh /tests/",
            (self.dest / "tests/Dockerfile").read_text(),
        )
        self.assertTrue(os.access(self.dest / "tests/test.sh", os.X_OK))

    def test_shared_verifier_build_context(self):
        # Publisher archives set every file timestamp to zero. Docker must
        # see the same input bytes even when the correct letter changes.
        rows = [record(), dict(record(), id="2606.27329v2::alt2")]
        with patch.object(lmb_adapter, "load_june", return_value=rows):
            lmb_adapter.LiveMathematicianBenchAdapter(self.out).run()
        contexts = []
        for task, gold in zip(sorted(self.out.iterdir()), "BC", strict=True):
            config = tomllib.loads((task / "task.toml").read_text())
            self.assertEqual(config["verifier"].pop("env"), {"GOLD_LETTER": gold})
            self.assertNotIn("GOLD_LETTER", str(config))
            self.assertIn(
                "\\boxed{" + gold + "}", (task / "solution/solve.sh").read_text()
            )
            contexts.append(
                {
                    f.relative_to(task): (f.read_bytes(), f.stat().st_mode)
                    for root in ("tests", "environment")
                    for f in (task / root).rglob("*")
                    if f.is_file()
                }
            )
        self.assertEqual(contexts[0], contexts[1])

    def test_refuse_bad_data(self):
        with self.assertRaises(FileNotFoundError):
            lmb_adapter.load_june(self.root)
        (self.root / "hard-202606.json").write_text("[]")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            lmb_adapter.load_june(self.root)
        row = record()
        row["mcq"]["choices"][0]["text"] = "two"
        with self.assertRaisesRegex(ValueError, "Invalid multiple-choice"):
            lmb_adapter.Question.from_record(row)
        with self.assertRaisesRegex(ValueError, "Invalid source ID"):
            lmb_adapter.Question.from_record(dict(record(), id="../outside"))

    def test_reject_unknown_and_duplicate_ids(self):
        with patch.object(lmb_adapter, "load_june", return_value=[record()]):
            for opts in ({"limit": 0}, {"task_ids": ["missing"]}):
                with self.assertRaises(ValueError):
                    lmb_adapter.LiveMathematicianBenchAdapter(self.out, **opts).run()
        with (
            patch.object(lmb_adapter, "load_june", return_value=[record(), record()]),
            self.assertRaisesRegex(ValueError, "Duplicate"),
        ):
            lmb_adapter.questions("202606", None)
        self.assertFalse(self.out.exists())

    def test_overwrite_and_link_protection(self):
        self.generate()
        test = self.dest / "tests/test.sh"
        previous = test.read_bytes()
        test.write_bytes(b"changed")
        with self.assertRaises(FileExistsError):
            self.regenerate(False)
        self.generate("--overwrite")
        self.assertEqual(test.read_bytes(), previous)
        save = self.root / "other"
        test.rename(save)
        test.symlink_to(save)
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            self.regenerate(True)
        self.assertEqual(save.read_bytes(), previous)

    def regenerate(self, overwrite):
        with patch.object(lmb_adapter, "load_june", return_value=[record()]):
            lmb_adapter.LiveMathematicianBenchAdapter(
                self.out, overwrite=overwrite
            ).run()

    def test_selection_is_label_and_row_order_independent(self):
        items = [lmb_adapter.Question(str(i), "x" * i, "A") for i in range(116)]
        sample = lmb_adapter.sample(items, "parity")
        sanity = lmb_adapter.sample(items, "sanity")
        self.assertEqual(
            (len(sample), len(sanity), len(set(sample + sanity))), (8, 5, 13)
        )
        reversed_items = [
            lmb_adapter.Question(q.source_id, q.prompt, "E") for q in reversed(items)
        ]
        self.assertEqual(
            [q.source_id for q in sample],
            [q.source_id for q in lmb_adapter.sample(reversed_items, "parity")],
        )
        self.assertEqual(
            [len(q.prompt) // 29 for q in sample], [0, 0, 1, 1, 2, 2, 3, 3]
        )

    def test_answer_precedence(self):
        for text, expected in [
            (r"\boxed{b} \boxed{C}", "B"),
            (r"boxed{A} \boxed{d}", "D"),
            ("answer is: e", "E"),
            ("Answer (C)", "C"),
            ("conclusion\nb.", "B"),
            ("", None),
            ("AB", None),
            (r"\boxed{F}", None),
            ("\x08oxed{A}", None),
        ]:
            self.assertEqual(GRADE["extract_answer"](text), expected)

    def test_invalid_answer_files(self):
        p = self.root / "answer.txt"
        self.assertEqual(GRADE["read_answer"](p), "")
        for data in [b"\xffA", b"A" * (GRADE["MAX_BYTES"] + 1)]:
            p.write_bytes(data)
            self.assertEqual(GRADE["read_answer"](p), "")
        p.write_bytes(b"B")
        link = self.root / "linked"
        link.symlink_to(p)
        self.assertEqual(GRADE["read_answer"](link), "")
        self.assertEqual(GRADE["read_answer"](self.root), "")
        self.assertEqual(GRADE["read_answer"](p), "B")
