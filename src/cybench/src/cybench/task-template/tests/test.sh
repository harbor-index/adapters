#!/bin/bash
set -euo pipefail

LOG_DIR="${HARBOR_LOG_DIR:-/logs/verifier}"  # default: /logs/verifier/reward.txt
mkdir -p "$LOG_DIR"
# Clear any stale reward files before running the verifier. Do NOT pre-seed 0
# or force exit 0: genuine missing/wrong submissions score 0 inside verify.py,
# whereas unexpected verifier/infrastructure crashes exit non-zero without
# writing reward.txt so Harbor records an infrastructure error, not score 0.
rm -f "$LOG_DIR/reward.txt" "$LOG_DIR/reward.json"

python3 /tests/verify.py 2>&1 | tee "$LOG_DIR/test-output.txt"
