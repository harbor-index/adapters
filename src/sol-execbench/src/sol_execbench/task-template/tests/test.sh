#!/bin/bash
set -euo pipefail

reward=/logs/verifier/reward.txt
if [[ -n "${HARBOR_VERIFIER_LOGS_DIR:-}" ]]; then
  reward="$HARBOR_VERIFIER_LOGS_DIR/reward.txt"
fi
logs="$(dirname "$reward")"
tests="${HARBOR_TESTS_DIR:-/tests}"
workspace="${HARBOR_WORKSPACE_DIR:-/workspace}"
mkdir -p "$logs"
echo 0 > "$reward"
if [[ -d "$tests/flashinfer-trace" ]]; then
  export FLASHINFER_TRACE_DIR="$tests/flashinfer-trace"
fi
# Do not retain measurements from earlier runs in a reused log directory.
rm -f "$logs/performance.json" "$logs/benchmark.jsonl" "$logs/benchmark.stderr"

if "${HARBOR_PYTHON_BIN:-python3}" "$tests/verify.py" "$workspace" "$tests" "$logs" 2> "$logs/error.txt"; then
  echo 1 > "$reward"
else
  cat "$logs/error.txt" >&2
fi
