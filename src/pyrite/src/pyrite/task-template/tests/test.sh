#!/bin/bash
set -euo pipefail
mkdir -p /logs/verifier
# verify.py writes the reward to /logs/verifier/reward.txt
python3 /tests/verify.py
