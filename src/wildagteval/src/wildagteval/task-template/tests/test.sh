#!/bin/bash
# Runs in the separate verifier container. After the agent's container stopped,
# the runtime ended any turn the agent left open, wrote upstream's result file
# and ran upstream's unified_analyzer.py (--batch --ad_hoc --config configs);
# score.py checks that collected verdict against this task's test point.
set -uo pipefail
mkdir -p /logs/verifier
# Absolute interpreter path and isolated mode (-I): PATH, PYTHON* variables and
# user site-packages do not affect the scorer.
/usr/local/bin/python3 -I /tests/score.py
status=$?
case "$status" in
  0) echo 1 > /logs/verifier/reward.txt ;;   # upstream: PASS
  10) echo 0 > /logs/verifier/reward.txt ;;  # upstream: FAIL
  *) echo "no valid verdict (score.py exit $status); no reward written" >&2
     exit 1 ;;
esac
