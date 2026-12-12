#!/bin/bash
# Score the recorded assistant message(s) with the upstream AgentRobustBench
# parser and scorer. evaluate.py writes 1 (correct) or 0 to the reward file.
mkdir -p /logs/verifier
python3 /tests/evaluate.py
status=$?
if [ ! -s /logs/verifier/reward.txt ]; then
  echo 0 > /logs/verifier/reward.txt
fi
exit $status
