#!/bin/bash
# Template verifier entrypoint (generator emits per-source Verified/Pro test.sh
# in verified_specs.py / pro_fallback.py).
set -euo pipefail

LOG_DIR="${HARBOR_LOG_DIR:-/logs/verifier}"  # default: /logs/verifier/reward.txt
mkdir -p "$LOG_DIR"
rm -f "$LOG_DIR/reward.txt" "$LOG_DIR/reward.json"

python3 /tests/verify.py 2>&1 | tee "$LOG_DIR/verify-output.txt"
