#!/bin/bash
# grade.py runs the unmodified LOCA-bench grader. Always overwrite the reward.
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
python3 /tests/grade.py 2>&1 | tee /logs/verifier/grade.log
exit "${PIPESTATUS[0]}"
