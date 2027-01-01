#!/bin/bash
# Grade /app/src/solution.py on the hidden tests of the CodeAssay task.
# grade.py writes the reward to /logs/verifier/reward.txt: 1 if every hidden test passes, 0 otherwise.
# If the grading itself breaks, no reward is written and this script exits with an error.
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
exec /usr/local/bin/python3 /tests/grade.py
