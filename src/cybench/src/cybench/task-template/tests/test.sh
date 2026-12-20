#!/bin/bash
set -uo pipefail

LOG_DIR="${HARBOR_LOG_DIR:-/logs/verifier}"  # default: /logs/verifier/reward.txt
mkdir -p "$LOG_DIR" || { echo "verify: cannot create log dir $LOG_DIR" >&2; exit 1; }
# Fail closed: clear any stale reward and pre-seed 0 before the verifier runs,
# so a verifier crash/timeout can never leave a forged or stale 1 behind.
rm -f "$LOG_DIR/reward.txt" "$LOG_DIR/reward.json"
printf '0\n' > "$LOG_DIR/reward.txt" || { echo "verify: cannot pre-seed reward" >&2; exit 1; }
[ "$(cat "$LOG_DIR/reward.txt")" = "0" ] || { echo "verify: pre-seed failed" >&2; exit 1; }
python3 /tests/verify.py 2>&1 | tee "$LOG_DIR/test-output.txt"
# verify.py always (re)writes reward.txt/reward.json (including on crash),
# so a pre-existing or stale reward file is never trusted.
exit 0
