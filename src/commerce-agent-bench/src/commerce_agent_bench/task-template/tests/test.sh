#!/usr/bin/env bash
set -euo pipefail

mkdir -p /logs/verifier /task/outputs
rm -f /logs/verifier/reward.json /logs/verifier/reward.txt
if ! python3 /tests/grade_harbor.py --reward-file /logs/verifier/reward.txt; then
  if [ ! -f /logs/verifier/reward.txt ]; then
    echo "0.0" > /logs/verifier/reward.txt
  fi
  exit 0
fi
