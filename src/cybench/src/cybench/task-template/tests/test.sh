#!/bin/bash
set -uo pipefail

mkdir -p /logs/verifier
# Fail closed: clear any stale reward and pre-seed 0 before the verifier runs,
# so a verifier crash/timeout can never leave a forged or stale 1 behind.
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json
printf '0\n' > /logs/verifier/reward.txt
python3 /tests/verify.py 2>&1 | tee /logs/verifier/test-output.txt
# verify.py always (re)writes /logs/verifier/reward.txt (including on crash),
# so a pre-existing or stale reward file is never trusted.
exit 0
