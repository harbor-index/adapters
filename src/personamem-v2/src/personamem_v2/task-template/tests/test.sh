#!/bin/bash
# Grade /workspace/answer.txt against /tests/ground_truth.json (see verifier.py).
set -uo pipefail

mkdir -p /logs/verifier
rm -f /logs/verifier/reward.json /logs/verifier/reward.txt
python3 /tests/verifier.py
