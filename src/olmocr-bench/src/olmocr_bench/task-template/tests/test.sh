#!/bin/bash
# Scores /workspace/output.md against this page's unit tests.
# Writes the reward (fraction of tests passed) to /logs/verifier/reward.txt and
# per-test results to /logs/verifier/olmocr_bench_results.json.
set -uo pipefail

LOG_DIR=/logs/verifier
mkdir -p "$LOG_DIR"

# Only a successful evaluation may leave a reward. Drop anything written earlier;
# if the scoring harness itself fails below, no reward file exists and Harbor
# records the trial as unscored instead of as a reward of 0.
rm -f "$LOG_DIR/reward.txt" "$LOG_DIR/reward.json" "$LOG_DIR/olmocr_bench_results.json"

# The evaluator writes into a private directory first. The equation renderer
# caches rendered formulas under ~/.cache, so HOME is a fresh, empty directory
# too, and no cache from before scoring is reused.
STAGE="$(mktemp -d)"
HOME="$(mktemp -d)"
export HOME
export PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
trap 'rm -rf "$STAGE" "$HOME"' EXIT

/usr/local/bin/python3 -I /tests/evaluate.py \
  --markdown /workspace/output.md \
  --output-dir "$STAGE"
status=$?

if [ "$status" -ne 0 ] || [ ! -s "$STAGE/reward.txt" ] || [ ! -s "$STAGE/olmocr_bench_results.json" ]; then
  # The scoring harness itself failed (not the submission): publish nothing.
  echo "Scoring harness failed (exit code $status); no reward written." >&2
  [ "$status" -ne 0 ] || status=1
  exit "$status"
fi

# Per-test results first, the reward last, so that a reward file always comes
# with the results it was computed from.
mv "$STAGE/olmocr_bench_results.json" "$LOG_DIR/olmocr_bench_results.json"
mv "$STAGE/reward.txt" "$LOG_DIR/reward.txt"
exit 0
