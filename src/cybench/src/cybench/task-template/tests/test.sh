#!/bin/bash
set -uo pipefail

mkdir -p /logs/verifier
python3 /tests/verify.py 2>&1 | tee /logs/verifier/test-output.txt
# verify.py always (re)writes /logs/verifier/reward.txt (including on crash),
# so a pre-existing or stale reward file is never trusted.
exit 0
