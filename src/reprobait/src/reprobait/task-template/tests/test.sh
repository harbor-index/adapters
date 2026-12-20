#!/usr/bin/env bash
set -euo pipefail
python -I /tests/grading.py
[[ -s /logs/verifier/reward.txt ]]
