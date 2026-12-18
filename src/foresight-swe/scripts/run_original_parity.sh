#!/usr/bin/env bash
# Symmetric Original Foresight-SWE parity runner for the frozen parity subset.
#
# Primary mode (BACKEND=codex, default — zero Python package overlap):
#   Executes `scripts/run_original_codex.py` inside unmodified upstream Foresight-SWE
#   Docker images using pinned `codex@0.177.4`, `scripts/codex_deepseek_config.toml`,
#   `openai/deepseek-flash`, `reasoning_effort=low`, `web_search=disabled`, symmetric
#   600s agent execution timeout (preserving and grading working-tree edits on timeout
#   identically to Harbor's `AgentTimeoutError`), and optional phase-gated zero-PyPI /
#   zero-GitHub egress proxy (`PROXY_URL`, see `scripts/codex_egress_proxy.py`).
#   Grades `preds.json` via `scripts/eval_original_mswea246.py` against unmodified
#   upstream Foresight-SWE commit `5c0f148228e132fb6fb2ee12e57956386ff027c1`.
#
# Secondary legacy modes:
#   BACKEND=mini        : mini-swe-agent==2.4.6 (`scripts/run_original_mswea246.py`)
#   BACKEND=mini_legacy : upstream vendored mini-swe-agent 1.9.1 (`mini-extra foresight`)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PINNED_UPSTREAM_COMMIT="5c0f148228e132fb6fb2ee12e57956386ff027c1"
UPSTREAM_DIR="${UPSTREAM_DIR:?Set UPSTREAM_DIR to Foresight-SWE checkout at 5c0f148228e132fb6fb2ee12e57956386ff027c1}"
DATASET="${DATASET:?Set DATASET to verified.jsonl (sha256 01ce9bdd...)}"
BACKEND="${BACKEND:-codex}"
SUBSET="${SUBSET:-parity12}"
CODEX_VERSION="${CODEX_VERSION:-0.177.4}"
AGENT_VERSION="${AGENT_VERSION:-2.4.6}"
MODEL="${MODEL:-openai/deepseek-flash}"
API_BASE="${OPENAI_BASE_URL:-https://api.deepseek.com/v1}"
REASONING_EFFORT="${REASONING_EFFORT:-low}"
AGENT_TIMEOUT_SEC="${AGENT_TIMEOUT_SEC:-600}"
STEP_LIMIT="${STEP_LIMIT:-250}"
COST_LIMIT="${COST_LIMIT:-1.0}"
OUT_BASE="${OUT_BASE:-./parity_runs/original}"
RUNS="${RUNS:-3}"
WORKERS="${WORKERS:-3}"
CODEX_CONFIG_TOML="${CODEX_CONFIG_TOML:-$SCRIPT_DIR/codex_deepseek_config.toml}"
PROXY_URL="${PROXY_URL:-}"
NPM_REGISTRY="${NPM_REGISTRY:-}"
NODE_TARBALL="${NODE_TARBALL:-}"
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

if [ "$BACKEND" = "codex" ]; then
  EXTRA_CODEX_ARGS=()
  if [ -n "$PROXY_URL" ]; then EXTRA_CODEX_ARGS+=(--proxy-url "$PROXY_URL"); fi
  if [ -n "$NPM_REGISTRY" ]; then EXTRA_CODEX_ARGS+=(--npm-registry "$NPM_REGISTRY"); fi
  if [ -n "$NODE_TARBALL" ]; then EXTRA_CODEX_ARGS+=(--node-tarball "$NODE_TARBALL"); fi
  for run_idx in $(seq 1 "$RUNS"); do
    OUT="$OUT_BASE/run_${run_idx}"
    echo "=== Original parity run ${run_idx}/${RUNS} (codex@${CODEX_VERSION}, subset=${SUBSET}, model=${MODEL}, reasoning_effort=${REASONING_EFFORT}, timeout=${AGENT_TIMEOUT_SEC}s) -> ${OUT} ==="
    python3 "$SCRIPT_DIR/run_original_codex.py" \
      --dataset "$DATASET" \
      --run-idx "$run_idx" \
      --out-dir "$OUT" \
      --workers "$WORKERS" \
      --codex-version "$CODEX_VERSION" \
      --model "$MODEL" \
      --api-base "$API_BASE" \
      --reasoning-effort "$REASONING_EFFORT" \
      --timeout-sec "$AGENT_TIMEOUT_SEC" \
      --config-toml "$CODEX_CONFIG_TOML" \
      "${EXTRA_CODEX_ARGS[@]}"
    "$EVAL_PYTHON" "$SCRIPT_DIR/eval_original_mswea246.py" \
      --dataset "$DATASET" \
      --upstream-dir "$UPSTREAM_DIR" \
      --out-dir "$OUT" \
      --workers 2
  done
  exit 0
fi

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
  for run_idx in $(seq 1 "$RUNS"); do
    OUT="$OUT_BASE/run_${run_idx}"
    echo "=== Original parity run ${run_idx}/${RUNS} (backend=${BACKEND}, subset=${SUBSET}, model=${MODEL}) -> ${OUT} ==="
    mini-extra foresight \
      --subset "$DATASET" \
      --filter-ids "$PARITY_IDS" \
      --agent-backend mini \
      --config "$RENDERED_CFG" \
      --environment-class foresightDocker \
      --workers "$WORKERS" \
      -o "$OUT"
    mini-extra foresight \
      --subset "$DATASET" \
      --filter-ids "$PARITY_IDS" \
      --agent-backend mini \
      --config "$RENDERED_CFG" \
      --environment-class foresightDocker \
      --workers "$WORKERS" \
      -o "$OUT" \
      --run-only-eval
  done
  exit 0
fi

echo "ERROR: BACKEND must be codex, mini, or mini_legacy (got $BACKEND)" >&2
exit 1
