"""Tests for the verifier's grade.py, which ports the official MMSI-Bench answer rule."""

import importlib.util
import random
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

GRADE = (
    Path(__file__).resolve().parents[1]
    / "src" / "mmsi_bench" / "task-template" / "tests" / "grade.py"
)

# Verbatim from openrobotlab/mmsi-bench@13e58a2b8b30d880d7e8a1e4a6aa1c0feda94cac,
# vlmeval/dataset/mmsi_bench.py lines 211-242.
UPSTREAM_EXTRACT = r'''
    def extract_single_choice_with_word_boundary(pred):
        """
        从预测文本中提取选项，并与正确答案比较。
        返回提取到的选项，如果没有找到则返回None。
        """
        if pred is None:
            return None

        # 确保pred是字符串类型
        try:
            pred = str(pred)
        except Exception:
            return None

        pattern_1 = r'``([^`]*)``'
        match = re.search(pattern_1, pred)
        if match:
            pred = match.group(1)  # 提取反引号之间的内容

        pattern_2 = r'`([^`]*)`'
        match = re.search(pattern_2, pred)
        if match:
            pred = match.group(1)  # 提取双反引号之间的内容

        pattern_3 = r'\b[A-D]\b(?!\s[a-zA-Z])'
        match = re.search(pattern_3, pred)
        if match:
            pred = match.group()  # 提取孤立的大写字母（排除"A bike"，不定冠词+空格+单词的情况）
        else:
            return None  # 如果没有匹配，返回 None

        return pred

'''

# Verbatim from the same file, lines 161-179 (inside MMSIBenchDataset.evaluate).
UPSTREAM_COMPARE = r'''
            # 如果提取到了有效选项，进行得分计算
            if extracted_pred is not None:
                answer = gt.lower().replace("\n", " ").strip()
                predict = extracted_pred.lower().replace("\n", " ").strip()
                try:
                    if answer == predict[0]:
                        data.at[idx, 'score'] = 1.0
                        correct += 1
                    elif predict[0] == "(" and answer == predict[1]:
                        data.at[idx, 'score'] = 1.0
                        correct += 1
                    elif predict[0:7] == "option " and answer == predict[7]:
                        data.at[idx, 'score'] = 1.0
                        correct += 1
                    elif predict[0:14] == "the answer is " and answer == predict[14]:
                        data.at[idx, 'score'] = 1.0
                        correct += 1
                except Exception:
                    pass
'''

CASES = [("``A``", "A"), ("`B`", "B"), ("The answer is C.", "C"), ("A bike is near the door, so D", "D"),
         ("ABCD", None), ("", None), ("a", None), ("``E``", None), ("(B)", "B"), ("Answer: A, B", "A"),
         ("I choose `C` not ``D``", "D"), ("``A cat``", None), ("``b``", None)]

TOKENS = ["A", "B", "C", "D", "E", "a", "b", "`", "``", "```", " ", "\n", "(", ")", ".", ",", ":",
          "option ", "the answer is ", "bike", "Answer", "\u00e9"]


def load_grade():
    spec = importlib.util.spec_from_file_location("mmsi_grade", GRADE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Frame:
    """Stands in for the pandas DataFrame the upstream block writes scores into."""

    def __init__(self):
        self.at = {}


def upstream_functions():
    ns = {"re": re}
    exec(textwrap.dedent(UPSTREAM_EXTRACT), ns)
    body = textwrap.indent(textwrap.dedent(UPSTREAM_COMPARE).strip("\n"), "    ")
    src = (
        "def compare(gt, extracted_pred):\n"
        "    data = _Frame()\n    idx = 0\n    correct = 0\n"
        f"{body}\n"
        "    return int(data.at.get((idx, 'score'), 0.0))\n"
    )
    ns2 = {"_Frame": _Frame}
    exec(src, ns2)
    return ns["extract_single_choice_with_word_boundary"], ns2["compare"]


def corpus(n=20000, seed=0):
    rng = random.Random(seed)
    return ["".join(rng.choice(TOKENS) for _ in range(rng.randint(0, 12))) for _ in range(n)]


class ExtractionTests(unittest.TestCase):
    def test_upstream_cases(self):
        grade = load_grade()
        for text, want in CASES:
            with self.subTest(text=text):
                self.assertEqual(grade.extract_single_choice_with_word_boundary(text), want)

    def test_matches_upstream_function(self):
        grade = load_grade()
        upstream_extract, _ = upstream_functions()
        for text in corpus():
            self.assertEqual(
                grade.extract_single_choice_with_word_boundary(text), upstream_extract(text), repr(text)
            )

    def test_score_matches_upstream_comparison(self):
        grade = load_grade()
        upstream_extract, upstream_compare = upstream_functions()
        seen = set()
        for text in corpus():
            for gold in "ABCD":
                want = upstream_compare(gold, upstream_extract(text))
                seen.add(want)
                self.assertEqual(grade.score(text, gold), want, (text, gold))
        self.assertEqual(seen, {0, 1})  # the corpus exercises both outcomes


class CliTests(unittest.TestCase):
    def run_grade(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-S", str(GRADE), *args], capture_output=True, text=True, timeout=60
        )

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            answer = Path(tmp) / "answer.txt"
            answer.write_bytes(b"``B``")
            for gold, want in (("B", "1"), ("C", "0")):
                with self.subTest(gold=gold):
                    done = self.run_grade(str(answer), gold)
                    self.assertEqual((done.returncode, done.stdout.strip()), (0, want), done.stderr)
            for path in (Path(tmp) / "missing.txt", Path(tmp)):
                with self.subTest(path=path):
                    done = self.run_grade(str(path), "B")
                    self.assertEqual((done.returncode, done.stdout.strip()), (0, "0"), done.stderr)
            answer.write_bytes(b"\xff\xfe``B``")
            done = self.run_grade(str(answer), "B")
            self.assertEqual((done.returncode, done.stdout.strip()), (0, "1"), done.stderr)
            done = self.run_grade(str(answer))
            self.assertEqual(done.returncode, 2)


class TestScriptTests(unittest.TestCase):
    """tests/test.sh, run with its container paths moved into a temporary folder."""

    def run_script(self, grade_source: str, answer: bytes, gold: str = "B"):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (tmp / "tests").mkdir()
        (tmp / "logs" / "artifacts").mkdir(parents=True)
        (tmp / "logs" / "verifier").mkdir()
        (tmp / "tests" / "grade.py").write_text(grade_source, encoding="utf-8")
        (tmp / "logs" / "artifacts" / "answer.txt").write_bytes(answer)
        stale = tmp / "logs" / "verifier" / "reward.txt"
        stale.write_text("1\n")  # left by an earlier verifier run
        script = (GRADE.parent / "test.sh").read_text(encoding="utf-8")
        script = script.replace("python -I -S", f"{sys.executable} -I -S")
        script = script.replace("/tests/", f"{tmp}/tests/").replace("/logs/", f"{tmp}/logs/")
        done = subprocess.run(["sh", "-c", script], capture_output=True, text=True, timeout=60,
                              env={"GOLD_LETTER": gold, "PATH": "/usr/bin:/bin"})
        return done, stale

    def test_writes_the_grader_output(self):
        done, reward = self.run_script(GRADE.read_text(encoding="utf-8"), b"``C``")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(reward.read_text(), "0\n")

    def test_writes_no_reward_when_the_grader_fails(self):
        done, reward = self.run_script("import sys\nsys.exit('grader crashed')\n", b"``B``")
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(reward.exists())


if __name__ == "__main__":
    unittest.main()
