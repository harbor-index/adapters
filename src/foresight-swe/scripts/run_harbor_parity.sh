#!/usr/bin/env bash
# Symmetric Harbor parity runner for the frozen parity subset (`--split parity`).
#
# Primary mode (AGENT=codex, default — zero Python package overlap):
#   Matches `scripts/run_original_parity.sh` (`BACKEND=codex`) with pinned
#   `codex@0.177.4`, `openai/deepseek-flash` (DeepSeek-V4.1-Flash via Responses API),
#   `reasoning_effort=low`, `disable_web_search=true`, `scripts/codex_deepseek_config.toml`,
#   symmetric 600s agent execution timeout (`--agent-timeout-multiplier 0.111111`,
#   verifier timeout unchanged at 1.0x), and optional phase-gated zero-PyPI /
#   zero-GitHub egress proxy (`PROXY_URL`, see `scripts/codex_egress_proxy.py`).
#
# Legacy diagnostic mode (AGENT=mini-swe-agent):
#   Matches `BACKEND=mini` (`mini-swe-agent@2.4.6`).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ADAPTER_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
SUBSET="${SUBSET:-parity12}"
PARITY_DATASET_DIR="${PARITY_DATASET_DIR:-$ADAPTER_DIR/datasets/foresight-swe-${SUBSET}}"
AGENT="${AGENT:-codex}"
CODEX_VERSION="${CODEX_VERSION:-0.177.4}"
AGENT_VERSION="${AGENT_VERSION:-2.4.6}"
MODEL="${MODEL:-openai/deepseek-flash}"
REASONING_EFFORT="${REASONING_EFFORT:-low}"
AGENT_TIMEOUT_MULTIPLIER="${AGENT_TIMEOUT_MULTIPLIER:-0.111111}"
AGENT_SETUP_TIMEOUT_MULTIPLIER="${AGENT_SETUP_TIMEOUT_MULTIPLIER:-5.0}"
STEP_LIMIT="${STEP_LIMIT:-250}"
COST_LIMIT="${COST_LIMIT:-1.0}"
RUNS="${RUNS:-3}"
CONCURRENCY="${CONCURRENCY:-3}"
DATASET_PATH="${DATASET_PATH:-}"
CODEX_CONFIG_TOML="${CODEX_CONFIG_TOML:-$SCRIPT_DIR/codex_deepseek_config.toml}"
PROXY_URL="${PROXY_URL:-}"
NPM_REGISTRY="${NPM_REGISTRY:-}"
OVERRIDE_YAML="${OVERRIDE_YAML:-$SCRIPT_DIR/harbor_mswea_override.yaml}"
REGISTRY_JSON="${REGISTRY_JSON:-$SCRIPT_DIR/deepseek_flash_registry.json}"
OUT_DIR="${OUT_DIR:-$ADAPTER_DIR/parity_runs/harbor}"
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
AGENT_ENVS=()
TIMEOUT_FLAGS=(--agent-setup-timeout-multiplier "$AGENT_SETUP_TIMEOUT_MULTIPLIER")

if [ "$AGENT" = "codex" ]; then
  AGENT_KWARGS+=(
    --ak "version=${CODEX_VERSION}"
    --ak "disable_web_search=true"
    --ak "config=${CODEX_CONFIG_TOML}"
  )
  AGENT_ENVS+=(--ae "METHOD=script")
  TIMEOUT_FLAGS+=(--agent-timeout-multiplier "$AGENT_TIMEOUT_MULTIPLIER")
  if [ -n "$PROXY_URL" ]; then
    PROXY_HOST="$(python3 -c 'import sys; from urllib.parse import urlsplit; print(urlsplit(sys.argv[1]).hostname or "")' "$PROXY_URL")"
    AGENT_ENVS+=(
      --ae "http_proxy=${PROXY_URL}"
      --ae "https_proxy=${PROXY_URL}"
      --ae "no_proxy=172.17.0.1,127.0.0.1,localhost"
    )
    if [ -n "$PROXY_HOST" ]; then
      AGENT_ENVS+=(--allow-agent-host "${PROXY_HOST}")
    fi
  fi
  if [ -n "$NPM_REGISTRY" ]; then
    AGENT_ENVS+=(--ae "NPM_CONFIG_REGISTRY=${NPM_REGISTRY}")
  fi
elif [ "$AGENT" = "mini-swe-agent" ]; then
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
fi

mkdir -p "$OUT_DIR"
for run_idx in $(seq 1 "$RUNS"); do
  echo "=== Harbor parity run ${run_idx}/${RUNS} (agent=${AGENT}, subset=${SUBSET}, model=${MODEL}, reasoning_effort=${REASONING_EFFORT}) ==="
  harbor run \
    -p "$PARITY_DATASET_DIR" \
    -o "$OUT_DIR" \
    --job-name "run_${run_idx}" \
    -a "$AGENT" \
    -m "$MODEL" \
    "${AGENT_KWARGS[@]}" \
    "${AGENT_ENVS[@]}" \
    "${TIMEOUT_FLAGS[@]}" \
    -n "$CONCURRENCY"
done
