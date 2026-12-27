#!/bin/bash
# Turns the result written by the original benchmark's scorer into the reward.
# A scorer error is a failed trial, not a score of 0: no reward is written.
set -uo pipefail
mkdir -p /logs/verifier
python3 - <<'PY'
import json
import sys
from pathlib import Path

src = Path("/result/result.json")
try:
    data = json.loads(src.read_text())
except Exception as e:
    print(f"ERROR: no scorer result collected: {e}")
    sys.exit(1)
if data.get("score") is None:
    print(f"ERROR: scorer failed:\n{data.get('error')}")
    sys.exit(1)
score = max(0.0, min(1.0, float(data["score"])))
print(f"score: {score}; scorer output: {data.get('raw')}")
Path("/logs/verifier/reward.txt").write_text(str(score))
PY
