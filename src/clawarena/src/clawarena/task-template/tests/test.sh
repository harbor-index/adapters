#!/bin/bash
# Close the conversation, collect upstream's per-round results from the quizmaster,
# and write the reward (pass rate over scored rounds) to /logs/verifier/reward.txt.
set -uo pipefail
mkdir -p /logs/verifier
python3 /tests/score.py --reward-file /logs/verifier/reward.txt
