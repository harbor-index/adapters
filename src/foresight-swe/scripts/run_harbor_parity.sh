#!/usr/bin/env bash
# Symmetric Harbor parity runner for the frozen 24-task subset.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ADAPTER_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PARITY_DATASET_DIR="${PARITY_DATASET_DIR:-$ADAPTER_DIR/datasets/foresight-swe-parity}"
AGENT="${AGENT:-mini-swe-agent}"
MODEL="${MODEL:-deepseek/deepseek-v4-flash}"
RUNS="${RUNS:-3}"
CONCURRENCY="${CONCURRENCY:-4}"
DATASET_PATH="${DATASET_PATH:-}"

GEN_ARGS=(--split parity --output-dir "$PARITY_DATASET_DIR" --overwrite)
if [ -n "$DATASET_PATH" ]; then
  GEN_ARGS+=(--dataset-path "$DATASET_PATH")
fi

echo "=== Generating frozen 24-task parity subset ==="
(cd "$ADAPTER_DIR" && uv run foresight-swe "${GEN_ARGS[@]}")

for run_idx in $(seq 1 "$RUNS"); do
  echo "=== Harbor parity run ${run_idx}/${RUNS} ==="
  harbor run \
    -p "$PARITY_DATASET_DIR" \
    -a "$AGENT" \
    -m "$MODEL" \
    -n "$CONCURRENCY"
done
