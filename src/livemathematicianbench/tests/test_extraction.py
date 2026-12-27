import random
import re
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from livemathematicianbench.adapter import TEMPLATE

GRADER = TEMPLATE / "tests/grade.py"


class ExtractionTests(unittest.TestCase):
    def test_last_rule_matches_upstream(self):
        upstream = re.compile(r"\b([A-Ea-e])\b\s*[.)]?\s*$")
        fallback = runpy.run_path(str(GRADER))["RULES"][-1]
        rng = random.Random(116)
        for _ in range(2000):
            prefix = rng.choice(["", "A ", "word", "B.\n", "é", "_"])
            letter = rng.choice("ABCDEabcdef")
            gap = "".join(rng.choices(" \t\r\n\u00a0", k=rng.randrange(12)))
            suffix = rng.choice(["", ".", ")", ". )", "!", " C", "a"])
            text = (prefix + letter + gap + suffix + "\n").strip()
            expected = upstream.search(text)
            actual = fallback.search(text)
            self.assertEqual(actual and actual[1], expected and expected[1], repr(text))

    def test_invalid_suffix_after_long_whitespace_is_a_miss(self):
        # Keep a regression bounded even if the quadratic pattern returns.
        with tempfile.TemporaryDirectory() as tmp:
            answer = Path(tmp) / "answer.txt"
            answer.write_bytes(b"A" + b" " * 262144 + b"!")
            result = subprocess.run(
                [sys.executable, "-I", "-S", str(GRADER), str(answer), "A"],
                capture_output=True,
                check=True,
                timeout=10,
            )
            self.assertEqual(result.stdout, b"0\n")
