#!/bin/bash
set -uo pipefail

mkdir -p /logs/verifier
python3 /tests/verify.py 2>&1 | tee /logs/verifier/test-output.txt
# verify.py writes 1 or 0 to /logs/verifier/reward.txt; fall back to 0 so a
# verifier crash still yields a scored, failed run instead of a missing file.
[ -f /logs/verifier/reward.txt ] || printf '0\n' > /logs/verifier/reward.txt
exit 0
