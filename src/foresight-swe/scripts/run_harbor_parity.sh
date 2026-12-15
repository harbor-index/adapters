#!/usr/bin/env bash
# Symmetric Harbor parity runner for the frozen parity subset.
#
# Primary mode (AGENT=mini-swe-agent, default):
#   Matches `scripts/run_original_parity.sh` (`BACKEND=mini`) with pinned
#   `mini-swe-agent@2.4.6`, `openai/deepseek-flash` (DeepSeek-V4.1-Flash),
#   `reasoning_effort=high`, `step_limit=250`, `cost_limit=1.0`, and the exact
#   published `scripts/harbor_mswea_override.yaml` and `scripts/deepseek_flash_registry.json`.
# Optional secondary mode (AGENT=codex):
#   Matches `BACKEND=codex` (`codex@0.114.0`).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ADAPTER_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
SUBSET="${SUBSET:-parity12}"
PARITY_DATASET_DIR="${PARITY_DATASET_DIR:-$ADAPTER_DIR/datasets/foresight-swe-${SUBSET}}"
AGENT="${AGENT:-mini-swe-agent}"
AGENT_VERSION="${AGENT_VERSION:-2.4.6}"
CODEX_VERSION="${CODEX_VERSION:-0.114.0}"
MODEL="${MODEL:-openai/deepseek-flash}"
REASONING_EFFORT="${REASONING_EFFORT:-high}"
STEP_LIMIT="${STEP_LIMIT:-250}"
COST_LIMIT="${COST_LIMIT:-1.0}"
RUNS="${RUNS:-5}"
CONCURRENCY="${CONCURRENCY:-2}"
DATASET_PATH="${DATASET_PATH:-}"
OVERRIDE_YAML="${OVERRIDE_YAML:-$SCRIPT_DIR/harbor_mswea_override.yaml}"
REGISTRY_JSON="${REGISTRY_JSON:-$SCRIPT_DIR/deepseek_flash_registry.json}"
export LITELLM_LOCAL_MODEL_COST_MAP=True

case "$SUBSET" in
  parity12)
    GEN_ARGS=(--split parity --output-dir "$PARITY_DATASET_DIR" --overwrite)
    ;;
  parity24)
    GEN_ARGS=(--split raw212 --task-ids aiohttp__8302-8333 argocd__28815-29350 astro__14169-54793 attrs__1401-1417 axios__10833-11029 axios__5306-5353 caddy__6232-6429 django__29725-36197 django__35782-36314 django__35892-36949 hono__1428-39410 httpx__2252-2671 mypy__16388-16713 n8n__20755-25390 numpy__12065-21860 pillow__6444-6817 sklearn__29136-34224 sqlglot__7467-7491 svelte__12810-15446 svelte__13568-14229 svelte__15000-16021 svelte__17258-17819 tomlkit__151-236 urllib3__2565-3428 --output-dir "$PARITY_DATASET_DIR" --overwrite)
    ;;
  *)
    echo "ERROR: SUBSET must be parity12 or parity24 (got $SUBSET)" >&2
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
  MSWEA_CFG="$TMP_CFG_DIR/harbor_mswea_override.yaml"
  sed \
    -e "s|^  step_limit:.*|  step_limit: ${STEP_LIMIT}|" \
    -e "s|^  cost_limit:.*|  cost_limit: ${COST_LIMIT}|" \
    "$OVERRIDE_YAML" > "$MSWEA_CFG"
  AGENT_KWARGS+=(
    --ak "version=${AGENT_VERSION}"
    --ak "cost_limit=${COST_LIMIT}"
    --ak "model_api_format=openai_chat_completions"
    --ak "config_file=${MSWEA_CFG}"
  )
  if [ -f "$REGISTRY_JSON" ]; then
    AGENT_KWARGS+=(--ak "litellm_model_registry_file=${REGISTRY_JSON}")
  fi
elif [ "$AGENT" = "codex" ]; then
  AGENT_KWARGS+=(--ak "version=${CODEX_VERSION}")
fi

for run_idx in $(seq 1 "$RUNS"); do
  echo "=== Harbor parity run ${run_idx}/${RUNS} (agent=${AGENT}@${AGENT_VERSION}, subset=${SUBSET}, model=${MODEL}, cost_limit=${COST_LIMIT}) ==="
  harbor run \
    -p "$PARITY_DATASET_DIR" \
    -a "$AGENT" \
    -m "$MODEL" \
    "${AGENT_KWARGS[@]}" \
    -n "$CONCURRENCY"
done
