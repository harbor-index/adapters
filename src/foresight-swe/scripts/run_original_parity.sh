#!/usr/bin/env bash
# Symmetric Original Foresight-SWE parity runner for the frozen parity subset.
#
# Primary mode (BACKEND=mini, default):
#   Executes `scripts/run_original_mswea246.py` with `mini-swe-agent==2.4.6`
#   (via `MSWEA246_PYTHON` or `uv run --with mini-swe-agent==2.4.6`), using the exact
#   same `scripts/harbor_mswea_override.yaml` and `scripts/deepseek_flash_registry.json`
#   as `scripts/run_harbor_parity.sh` (`step_limit=250`, `cost_limit=1.0`), then grades
#   `preds.json` via `scripts/eval_original_mswea246.py` against unmodified upstream
#   Foresight-SWE commit `5c0f148228e132fb6fb2ee12e57956386ff027c1` (`evaluate_foresight`).
#
# Optional secondary modes:
#   BACKEND=mini_legacy : upstream vendored mini-swe-agent 1.9.1 (`mini-extra foresight`)
#   BACKEND=codex       : native Codex CLI (`codex@0.114.0`)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PINNED_UPSTREAM_COMMIT="5c0f148228e132fb6fb2ee12e57956386ff027c1"
UPSTREAM_DIR="${UPSTREAM_DIR:?Set UPSTREAM_DIR to Foresight-SWE checkout at 5c0f148228e132fb6fb2ee12e57956386ff027c1}"
DATASET="${DATASET:?Set DATASET to verified.jsonl (sha256 01ce9bdd...)}"
BACKEND="${BACKEND:-mini}"
SUBSET="${SUBSET:-parity12}"
AGENT_VERSION="${AGENT_VERSION:-2.4.6}"
MODEL="${MODEL:-openai/deepseek-flash}"
API_BASE="${OPENAI_BASE_URL:-https://api.deepseek.com/v1}"
CODEX_VERSION="${CODEX_VERSION:-0.114.0}"
REASONING_EFFORT="${REASONING_EFFORT:-high}"
STEP_LIMIT="${STEP_LIMIT:-250}"
COST_LIMIT="${COST_LIMIT:-1.0}"
OUT_BASE="${OUT_BASE:-./parity_runs/original}"
RUNS="${RUNS:-5}"
WORKERS="${WORKERS:-2}"
OVERRIDE_YAML="${OVERRIDE_YAML:-$SCRIPT_DIR/harbor_mswea_override.yaml}"
REGISTRY_JSON="${REGISTRY_JSON:-$SCRIPT_DIR/deepseek_flash_registry.json}"
EVAL_PYTHON="${EVAL_PYTHON:-python3}"
export QUARANTINE_BASE="${QUARANTINE_BASE:-/tmp/foresight_quarantine}"
export FORESIGHT_REUSE_ENV=1
export LITELLM_LOCAL_MODEL_COST_MAP=True

ACTUAL_SHA="$(git -C "$UPSTREAM_DIR" rev-parse HEAD)"
if [ "$ACTUAL_SHA" != "$PINNED_UPSTREAM_COMMIT" ]; then
  echo "ERROR: UPSTREAM_DIR ($UPSTREAM_DIR) is at $ACTUAL_SHA, expected pinned $PINNED_UPSTREAM_COMMIT" >&2
  exit 1
fi

PARITY12_IDS="aiohttp__8302-8333|argocd__28815-29350|astro__14169-54793|attrs__1401-1417|django__29725-36197|django__35782-36314|hono__1428-39410|httpx__2252-2671|pillow__6444-6817|sklearn__29136-34224|svelte__15000-16021|svelte__17258-17819"
PARITY24_IDS="aiohttp__8302-8333|argocd__28815-29350|astro__14169-54793|attrs__1401-1417|axios__10833-11029|axios__5306-5353|caddy__6232-6429|django__29725-36197|django__35782-36314|django__35892-36949|hono__1428-39410|httpx__2252-2671|mypy__16388-16713|n8n__20755-25390|numpy__12065-21860|pillow__6444-6817|sklearn__29136-34224|sqlglot__7467-7491|svelte__12810-15446|svelte__13568-14229|svelte__15000-16021|svelte__17258-17819|tomlkit__151-236|urllib3__2565-3428"

case "$SUBSET" in
  parity12) PARITY_IDS="$PARITY12_IDS" ;;
  parity24) PARITY_IDS="$PARITY24_IDS" ;;
  *) echo "ERROR: SUBSET must be parity12 or parity24 (got $SUBSET)" >&2; exit 1 ;;
esac

mkdir -p "$QUARANTINE_BASE" "$OUT_BASE"

if [ "$BACKEND" = "mini" ]; then
  for run_idx in $(seq 1 "$RUNS"); do
    OUT="$OUT_BASE/run_${run_idx}"
    echo "=== Original parity run ${run_idx}/${RUNS} (mini-swe-agent==${AGENT_VERSION}, subset=${SUBSET}, model=${MODEL}, cost_limit=${COST_LIMIT}) -> ${OUT} ==="
    if [ -n "${MSWEA246_PYTHON:-}" ]; then
      "$MSWEA246_PYTHON" "$SCRIPT_DIR/run_original_mswea246.py" \
        --dataset "$DATASET" \
        --subset "$SUBSET" \
        --run-idx "$run_idx" \
        --out-dir "$OUT" \
        --workers "$WORKERS" \
        --model "$MODEL" \
        --api-base "$API_BASE" \
        --reasoning-effort "$REASONING_EFFORT" \
        --step-limit "$STEP_LIMIT" \
        --cost-limit "$COST_LIMIT" \
        --override-yaml "$OVERRIDE_YAML" \
        --registry-json "$REGISTRY_JSON"
    else
      uv run --with "mini-swe-agent==${AGENT_VERSION}" python3 "$SCRIPT_DIR/run_original_mswea246.py" \
        --dataset "$DATASET" \
        --subset "$SUBSET" \
        --run-idx "$run_idx" \
        --out-dir "$OUT" \
        --workers "$WORKERS" \
        --model "$MODEL" \
        --api-base "$API_BASE" \
        --reasoning-effort "$REASONING_EFFORT" \
        --step-limit "$STEP_LIMIT" \
        --cost-limit "$COST_LIMIT" \
        --override-yaml "$OVERRIDE_YAML" \
        --registry-json "$REGISTRY_JSON"
    fi
    "$EVAL_PYTHON" "$SCRIPT_DIR/eval_original_mswea246.py" \
      --dataset "$DATASET" \
      --upstream-dir "$UPSTREAM_DIR" \
      --out-dir "$OUT" \
      --workers "$WORKERS"
  done
  exit 0
fi

TMP_CFG_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_CFG_DIR"' EXIT

if [ "$BACKEND" = "mini_legacy" ]; then
  CONFIG="${CONFIG:-$SCRIPT_DIR/foresight_deepseek_parity.yaml}"
  RENDERED_CFG="$TMP_CFG_DIR/foresight_deepseek_parity.yaml"
  sed \
    -e "s|^  model_name:.*|  model_name: \"${MODEL}\"|" \
    -e "s|^  step_limit:.*|  step_limit: ${STEP_LIMIT}|" \
    -e "s|^  cost_limit:.*|  cost_limit: ${COST_LIMIT}|" \
    -e "s|^    reasoning_effort:.*|    reasoning_effort: \"${REASONING_EFFORT}\"|" \
    "$CONFIG" > "$RENDERED_CFG"
  if [ -n "${OPENAI_BASE_URL:-}" ]; then
    sed -i "s|^    custom_llm_provider:.*|    custom_llm_provider: openai\n    api_base: \"${OPENAI_BASE_URL}\"|" "$RENDERED_CFG"
  fi
  UPSTREAM_BACKEND="mini"
elif [ "$BACKEND" = "codex" ]; then
  CONFIG="${CONFIG:-$SCRIPT_DIR/foresight_codex_parity.yaml}"
  RENDERED_CFG="$TMP_CFG_DIR/foresight_codex_parity.yaml"
  sed \
    -e "s|^  cli_model:.*|  cli_model: \"${MODEL}\"|" \
    -e "s|^  cli_version:.*|  cli_version: \"${CODEX_VERSION}\"|" \
    -e "s|model_reasoning_effort=\"[^\"]*\"|model_reasoning_effort=\"${REASONING_EFFORT}\"|" \
    "$CONFIG" > "$RENDERED_CFG"
  UPSTREAM_BACKEND="codex"
else
  echo "ERROR: BACKEND must be mini, mini_legacy, or codex (got $BACKEND)" >&2
  exit 1
fi

for run_idx in $(seq 1 "$RUNS"); do
  OUT="$OUT_BASE/run_${run_idx}"
  echo "=== Original parity run ${run_idx}/${RUNS} (backend=${BACKEND}, subset=${SUBSET}, model=${MODEL}) -> ${OUT} ==="
  mini-extra foresight \
    --subset "$DATASET" \
    --filter-ids "$PARITY_IDS" \
    --agent-backend "$UPSTREAM_BACKEND" \
    --config "$RENDERED_CFG" \
    --environment-class foresightDocker \
    --workers "$WORKERS" \
    -o "$OUT"
  mini-extra foresight \
    --subset "$DATASET" \
    --filter-ids "$PARITY_IDS" \
    --agent-backend "$UPSTREAM_BACKEND" \
    --config "$RENDERED_CFG" \
    --environment-class foresightDocker \
    --workers "$WORKERS" \
    -o "$OUT" \
    --run-only-eval
done
