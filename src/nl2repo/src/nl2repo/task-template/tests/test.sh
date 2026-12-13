#!/bin/bash
# Score the workspace and write /logs/verifier/reward.txt.
set -u
mkdir -p /logs/verifier
python3 /tests/grade.py
status=$?
if [ ! -s /logs/verifier/reward.txt ]; then
  echo 0 > /logs/verifier/reward.txt
fi
exit "$status"
