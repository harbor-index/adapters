#!/bin/bash
set -uo pipefail

mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json

# verify.py writes /logs/verifier/reward.txt. If the judge can't be reached it
# exits with an error and writes no reward, so the trial fails instead of scoring 0.
exec python3 -I /tests/verify.py
