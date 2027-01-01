#!/usr/bin/env bash
set -euo pipefail

mkdir -p /logs/verifier /task/outputs
rm -f /logs/verifier/reward.json /logs/verifier/reward.txt
exec python3 /tests/grade_harbor.py --reward-file /logs/verifier/reward.txt
