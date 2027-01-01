#!/bin/bash
set -euo pipefail

# grade.py writes the reward to /logs/verifier/reward.txt.
mkdir -p /logs/verifier
python3 -I /tests/grade.py
