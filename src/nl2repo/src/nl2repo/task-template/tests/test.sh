#!/bin/bash
# Score the workspace and write /logs/verifier/reward.txt.
# Write 0 first so a crash, or a reward left by the agent, cannot score.
set -u
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
python3 /tests/grade.py
if [ ! -s /logs/verifier/reward.txt ]; then
  echo 0 > /logs/verifier/reward.txt
fi
exit 0
