"""Only accept the final verdict published by the isolated lab, never client files."""

import json
from pathlib import Path

verdict = Path("/exchange/verdict.json")
if not verdict.exists():
    print("No completed submission.")
    raise SystemExit(0)

result = json.loads(verdict.read_text())
if result["task_name"] != "@TASK_NAME@" or not result["valid"]:
    raise RuntimeError("Invalid OpticsLab record")
print(json.dumps(result, sort_keys=True))
if result["full_calib"] is True:
    Path("/logs/verifier/reward.txt").write_text("1\n")
