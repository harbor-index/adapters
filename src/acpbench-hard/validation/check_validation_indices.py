"""Run in a disposable verifier container with a numeric val task mounted at /tests."""
import json
from pathlib import Path
import subprocess
import sys

record = json.loads(Path("/tests/record.json").read_text())
assert record["group"] == "validation_gen" and int(record["answer"]) >= 0
reference = str(record["answer"])
reward_file = Path("/logs/verifier/reward.txt")
reward_file.parent.mkdir(parents=True, exist_ok=True)
for answer, expected in [(reference, 1), ("9" * 310, 0), ("9" * 4301, 0), ("0" + reference, 0)]:
    Path("/app/answer.txt").write_text(answer)
    reward_file.unlink(missing_ok=True)
    subprocess.run([sys.executable, "/tests/verify.py"], check=True)
    assert float(reward_file.read_text()) == expected
print("Passed four validation-index controls")
