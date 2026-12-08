#!/usr/bin/env bash
# Symmetric Harbor parity runner for the frozen parity subset.
#
# Primary mode (AGENT=mini-swe-agent, default):
#   Matches `scripts/run_original_parity.sh` (`BACKEND=mini`) with `DeepSeek V4.1 Flash`
#   (2077AI OpenAI-compatible API via OPENAI_API_KEY + OPENAI_BASE_URL), identical
#   reasoning_effort, step_limit (250), and cost_limit (7.2).
# Optional secondary mode (AGENT=codex):
#   Matches `BACKEND=codex` (`codex@0.114.0`).
#
# Supports SUBSET=parity24 (default, 24 tasks = 11.32%) or SUBSET=parity12 (12 tasks = 5.66%).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ADAPTER_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
SUBSET="${SUBSET:-parity24}"
PARITY_DATASET_DIR="${PARITY_DATASET_DIR:-$ADAPTER_DIR/datasets/foresight-swe-${SUBSET}}"
AGENT="${AGENT:-mini-swe-agent}"
CODEX_VERSION="${CODEX_VERSION:-0.114.0}"
MODEL="${MODEL:-openai/deepseek-v4.1-flash}"
REASONING_EFFORT="${REASONING_EFFORT:-high}"
STEP_LIMIT="${STEP_LIMIT:-250}"
COST_LIMIT="${COST_LIMIT:-7.2}"
RUNS="${RUNS:-3}"
CONCURRENCY="${CONCURRENCY:-4}"
DATASET_PATH="${DATASET_PATH:-}"

PARITY12_IDS=(
  aiohttp__8302-8333 argocd__28815-29350 astro__14169-54793 attrs__1401-1417
  django__29725-36197 django__35782-36314 hono__1428-39410 httpx__2252-2671
  pillow__6444-6817 sklearn__29136-34224 svelte__15000-16021 svelte__17258-17819
)

case "$SUBSET" in
  parity24)
    GEN_ARGS=(--split parity --output-dir "$PARITY_DATASET_DIR" --overwrite)
    ;;
  parity12)
    GEN_ARGS=(--task-ids "${PARITY12_IDS[@]}" --output-dir "$PARITY_DATASET_DIR" --overwrite)
    ;;
  *)
    echo "ERROR: SUBSET must be parity24 or parity12 (got $SUBSET)" >&2
    exit 1
    ;;
esac

if [ -n "$DATASET_PATH" ]; then
  GEN_ARGS+=(--dataset-path "$DATASET_PATH")
fi

echo "=== Generating frozen ${SUBSET} subset -> ${PARITY_DATASET_DIR} ==="
(cd "$ADAPTER_DIR" && uv run foresight-swe "${GEN_ARGS[@]}")

TMP_CFG_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_CFG_DIR"' EXIT

AGENT_KWARGS=(--ak "reasoning_effort=${REASONING_EFFORT}")
if [ "$AGENT" = "mini-swe-agent" ]; then
  MSWEA_CFG="$TMP_CFG_DIR/mswea_override.yaml"
  cat << YAML > "$MSWEA_CFG"
agent:
  step_limit: ${STEP_LIMIT}
  cost_limit: ${COST_LIMIT}
model:
  model_kwargs:
    drop_params: true
    temperature: null
YAML
  AGENT_KWARGS+=(
    --ak "model_api_format=openai_chat_completions"
    --ak "config_file=${MSWEA_CFG}"
  )
elif [ "$AGENT" = "codex" ]; then
  AGENT_KWARGS+=(--ak "version=${CODEX_VERSION}")
fi

for run_idx in $(seq 1 "$RUNS"); do
  echo "=== Harbor parity run ${run_idx}/${RUNS} (agent=${AGENT}, subset=${SUBSET}, model=${MODEL}, effort=${REASONING_EFFORT}) ==="
  harbor run \
    -p "$PARITY_DATASET_DIR" \
    -a "$AGENT" \
    -m "$MODEL" \
    "${AGENT_KWARGS[@]}" \
    -n "$CONCURRENCY"
done
