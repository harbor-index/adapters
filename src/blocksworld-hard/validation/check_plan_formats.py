"""Run in the verifier image with a generated task mounted at /task."""
from pathlib import Path
import shutil
import subprocess

task = Path("/task")
for name in ("domain.pddl", "problem.pddl", "verify.py", "test.sh"):
    shutil.copyfile(task / "tests" / name, Path("/tests") / name)

reference = (task / "solution/plan.txt").read_bytes()
answer = Path("/app/plan.txt")
reward = Path("/logs/verifier/reward.txt")
for case, response, expected in [
    ("explanation", reference + b"\nExplanation follows.\n", 1),
    ("uppercase", reference.upper(), 1),
    ("indented line", b"  (unstack a b)\n" + reference, 1),
    ("malformed encoding", b"\xff", 0),
]:
    answer.write_bytes(response)
    reward.unlink(missing_ok=True)
    subprocess.run(["bash", "/tests/test.sh"], check=True, capture_output=True)
    assert float(reward.read_text()) == expected, case
print("Passed four verifier-entry plan format controls")
