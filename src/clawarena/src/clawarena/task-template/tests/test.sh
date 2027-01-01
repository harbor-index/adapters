#!/bin/bash
# Close the conversation, collect upstream's per-round results from the quizmaster,
# and write the reward (pass rate over scored rounds) to /logs/verifier/reward.txt.
# If score.py finds no valid result (quizmaster unreachable, upstream's loop failed,
# rounds missing) it writes no reward and this script fails.
set -euo pipefail
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
# Absolute interpreter path and isolated mode (-I): PATH, PYTHON* variables and
# user site-packages in the agent's container do not affect the scorer.
/usr/local/bin/python3 -I /tests/score.py --reward-file /logs/verifier/reward.txt
