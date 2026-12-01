#!/bin/bash
# Ask the wildagt-runtime service for upstream's verdict on this test point.
# The runtime ends any turn the agent left open, writes upstream's result file
# and runs upstream's unified_analyzer.py (--batch --ad_hoc --config configs).
set -uo pipefail
mkdir -p /logs/verifier
# Absolute interpreter path and isolated mode (-I): PATH, PYTHON* variables and
# user site-packages in the agent's container do not affect the scorer.
/usr/local/bin/python3 -I /tests/score.py
status=$?
case "$status" in
  0) echo 1 > /logs/verifier/reward.txt ;;   # upstream: PASS
  10) echo 0 > /logs/verifier/reward.txt ;;  # upstream: FAIL
  *) echo "no valid verdict (score.py exit $status); no reward written" >&2
     exit 1 ;;
esac
