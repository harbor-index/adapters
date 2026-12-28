#!/bin/bash
set -euo pipefail

mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
python3 -I /tests/grade.py --answer {answer_path} --reward /logs/verifier/reward.txt
