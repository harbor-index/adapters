#!/bin/bash
# Grades /app/answer.txt. verify.py writes 1 or 0 to /logs/verifier/reward.txt. If the grading
# itself fails, it exits non-zero and writes no reward, so that this is not taken for a wrong answer.
set -uo pipefail

mkdir -p /logs/verifier
exec python3 /tests/verify.py
