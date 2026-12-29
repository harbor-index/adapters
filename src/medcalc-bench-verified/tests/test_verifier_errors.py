"""Exercise the actual generated verifier with offline fixtures."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class VerifierErrorTests(unittest.TestCase):
    def test_answer_errors_and_infrastructure_failures_are_distinct(self):
        package = Path(__file__).parents[1] / "src/medcalc_bench_verified"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copyfile(package/"task-template/tests/grade.py", root/"grade.py")
            shutil.copyfile(package/"grading.py", root/"grading.py")
            scorer = root/"upstream_evaluate.py"
            scorer.write_text("def check_correctness(answer, gold, calculator, upper, lower):\n    return answer == gold\n")
            gold = root/"gold.json"
            good_gold = json.dumps({"Calculator ID": "1", "Ground Truth Answer": "5",
                                    "Lower Limit": "5", "Upper Limit": "5"})
            gold.write_text(good_gold)
            answer, reward = root/"answer.txt", root/"reward.txt"
            command = [sys.executable, "-I", "-c",
                       "import runpy,sys; from pathlib import Path; "
                       "runpy.run_path(sys.argv[1])['grade'](*map(Path,sys.argv[2:]))",
                       str(root/"grade.py"), str(root), str(answer), str(reward)]

            def run(expected):
                reward.unlink(missing_ok=True)
                result = subprocess.run(command, capture_output=True, text=True)
                if expected is None:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(reward.exists())
                else:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(reward.read_text(), f"{expected}\n")

            run(0)
            answer.write_text("5")
            run(1)
            answer.write_bytes(b"\xff")
            run(0)
            answer.write_text("1"*129)
            run(0)
            answer.unlink()
            target = root/"target.txt"
            target.write_text("5")
            answer.symlink_to(target)
            run(0)
            answer.unlink()
            gold.write_text("{")
            run(None)
            gold.write_text("{}")
            run(None)
            gold.write_text(good_gold)
            scorer.unlink()
            run(None)

    def test_shell_does_not_prewrite_a_reward(self):
        script = (Path(__file__).parents[1] /
                  "src/medcalc_bench_verified/task-template/tests/test.sh").read_text()
        self.assertNotIn("echo 0 >", script)
        self.assertIn("rm -f /logs/verifier/reward.txt", script)


if __name__ == "__main__":
    unittest.main()
