#!/usr/bin/env bash
# Symmetric Harbor parity runner for the frozen 24-task subset.
# Matches `scripts/run_original_parity.sh` in agent (`codex`), pinned version,
# model, reasoning_effort ("high"), timeout (5400s), and verbatim prompt.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ADAPTER_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PARITY_DATASET_DIR="${PARITY_DATASET_DIR:-$ADAPTER_DIR/datasets/foresight-swe-parity}"
AGENT="${AGENT:-codex}"
CODEX_VERSION="${CODEX_VERSION:-0.114.0}"
MODEL="${MODEL:-openai/gpt-5-mini}"
REASONING_EFFORT="${REASONING_EFFORT:-high}"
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
  echo "=== Harbor parity run ${run_idx}/${RUNS} (${AGENT}@${CODEX_VERSION}, model=${MODEL}) ==="
  harbor run \
    -p "$PARITY_DATASET_DIR" \
    -a "$AGENT" \
    -m "$MODEL" \
    --ak "version=${CODEX_VERSION}" \
    --ak "reasoning_effort=${REASONING_EFFORT}" \
    -n "$CONCURRENCY"
done
