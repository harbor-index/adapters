#!/bin/bash
set -euo pipefail
mkdir -p /logs/verifier
# judge.py writes /logs/verifier/reward.txt, or exits non-zero on a judge error.
python3 /tests/judge.py
