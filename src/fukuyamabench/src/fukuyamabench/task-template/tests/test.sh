#!/bin/bash
set -uo pipefail

mkdir -p /logs/verifier
python /tests/score.py \
  --response {response_path} \
  --reward-file /logs/verifier/reward.txt \
  --report-file /logs/verifier/report.json
