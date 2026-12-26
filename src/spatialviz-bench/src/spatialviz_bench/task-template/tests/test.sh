#!/bin/bash
set -uo pipefail

mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/report.json
python /tests/grade.py \
  --answer {answer_path} \
  --tests-dir /tests \
  --reward-file /logs/verifier/reward.txt \
  --report-file /logs/verifier/report.json
