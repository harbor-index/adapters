#!/bin/bash
# Score the recorded assistant message(s) with the upstream AgentRobustBench
# parser and scorer. evaluate.py writes 1 (correct) or 0 to
# /logs/verifier/reward.txt.
# If the verifier itself fails (for example, expected.json is missing), no
# reward is written, so Harbor reports a verifier error instead of a score of 0.
mkdir -p /logs/verifier
python3 /tests/evaluate.py
