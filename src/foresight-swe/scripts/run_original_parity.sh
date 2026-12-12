#!/usr/bin/env bash
# Symmetric upstream Foresight-SWE parity runner for the frozen parity subset.
#
# Primary mode (BACKEND=mini, default):
#   Uses native `mini-swe-agent` with `DeepSeek V4.1 Flash` (2077AI OpenAI-compatible API),
#   matching `scripts/run_harbor_parity.sh` (`AGENT=mini-swe-agent`).
# Optional secondary mode (BACKEND=codex):
#   Uses native Codex CLI (`codex@0.114.0`), matching `AGENT=codex`.
#
# Supports SUBSET=parity24 (default, 24 stratified tasks = 11.32%) or
# SUBSET=parity12 (nested 12-task subset = 5.66%, all 4 runners/languages, 12/12 offline oracle FRR=1.0).
#
# Requires:
#   - Pinned upstream checkout of https://github.com/shaswatpatel123/Foresight-SWE
#     at 5c0f148228e132fb6fb2ee12e57956386ff027c1 (`mini-extra` installed)
#   - OPENAI_API_KEY (and OPENAI_BASE_URL for 2077AI / OpenAI-compatible gateways)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PINNED_UPSTREAM_COMMIT="5c0f148228e132fb6fb2ee12e57956386ff027c1"
UPSTREAM_DIR="${UPSTREAM_DIR:-}"
DATASET="${DATASET:?Set DATASET to verified.jsonl (sha256 01ce9bdd...)}"
BACKEND="${BACKEND:-mini}"
SUBSET="${SUBSET:-parity24}"
MODEL="${MODEL:-openai/deepseek-v4.1-flash}"
CODEX_VERSION="${CODEX_VERSION:-0.114.0}"
REASONING_EFFORT="${REASONING_EFFORT:-high}"
STEP_LIMIT="${STEP_LIMIT:-250}"
COST_LIMIT="${COST_LIMIT:-7.2}"
OUT_BASE="${OUT_BASE:-./parity_runs/original}"
RUNS="${RUNS:-3}"
WORKERS="${WORKERS:-4}"
export QUARANTINE_BASE="${QUARANTINE_BASE:-/tmp/foresight_quarantine}"
export FORESIGHT_REUSE_ENV=1

if [ -n "$UPSTREAM_DIR" ]; then
  ACTUAL_SHA="$(git -C "$UPSTREAM_DIR" rev-parse HEAD)"
  if [ "$ACTUAL_SHA" != "$PINNED_UPSTREAM_COMMIT" ]; then
    echo "ERROR: UPSTREAM_DIR ($UPSTREAM_DIR) is at $ACTUAL_SHA, expected pinned $PINNED_UPSTREAM_COMMIT" >&2
    exit 1
  fi
fi

# Frozen 24-task stratified parity subset (seed 20261101, 11.32%)
PARITY24_IDS="aiohttp__8302-8333|argocd__28815-29350|astro__14169-54793|attrs__1401-1417|axios__10833-11029|axios__5306-5353|caddy__6232-6429|django__29725-36197|django__35782-36314|django__35892-36949|hono__1428-39410|httpx__2252-2671|mypy__16388-16713|n8n__20755-25390|numpy__12065-21860|pillow__6444-6817|sklearn__29136-34224|sqlglot__7467-7491|svelte__12810-15446|svelte__13568-14229|svelte__15000-16021|svelte__17258-17819|tomlkit__151-236|urllib3__2565-3428"

# Nested 12-task subset (5.66%, 11 repos, all 4 runners/languages, 12/12 verified offline FRR=1.0)
PARITY12_IDS="aiohttp__8302-8333|argocd__28815-29350|astro__14169-54793|attrs__1401-1417|django__29725-36197|django__35782-36314|hono__1428-39410|httpx__2252-2671|pillow__6444-6817|sklearn__29136-34224|svelte__15000-16021|svelte__17258-17819"

case "$SUBSET" in
  parity24) PARITY_IDS="$PARITY24_IDS" ;;
  parity12) PARITY_IDS="$PARITY12_IDS" ;;
  *) echo "ERROR: SUBSET must be parity24 or parity12 (got $SUBSET)" >&2; exit 1 ;;
esac

mkdir -p "$QUARANTINE_BASE" "$OUT_BASE"

TMP_CFG_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_CFG_DIR"' EXIT

if [ "$BACKEND" = "mini" ]; then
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
elif [ "$BACKEND" = "codex" ]; then
  CONFIG="${CONFIG:-$SCRIPT_DIR/foresight_codex_parity.yaml}"
  RENDERED_CFG="$TMP_CFG_DIR/foresight_codex_parity.yaml"
  sed \
    -e "s|^  cli_model:.*|  cli_model: \"${MODEL}\"|" \
    -e "s|^  cli_version:.*|  cli_version: \"${CODEX_VERSION}\"|" \
    -e "s|model_reasoning_effort=\"[^\"]*\"|model_reasoning_effort=\"${REASONING_EFFORT}\"|" \
    "$CONFIG" > "$RENDERED_CFG"
else
  echo "ERROR: BACKEND must be mini or codex (got $BACKEND)" >&2
  exit 1
fi

for run_idx in $(seq 1 "$RUNS"); do
  OUT="$OUT_BASE/run_${run_idx}"
  echo "=== Original parity run ${run_idx}/${RUNS} (backend=${BACKEND}, subset=${SUBSET}, model=${MODEL}, effort=${REASONING_EFFORT}) -> ${OUT} ==="
  mini-extra foresight \
    --subset "$DATASET" \
    --filter-ids "$PARITY_IDS" \
    --agent-backend "$BACKEND" \
    --config "$RENDERED_CFG" \
    --environment-class foresightDocker \
    --workers "$WORKERS" \
    -o "$OUT"
  mini-extra foresight \
    --subset "$DATASET" \
    --filter-ids "$PARITY_IDS" \
    --agent-backend "$BACKEND" \
    --config "$RENDERED_CFG" \
    --environment-class foresightDocker \
    --workers "$WORKERS" \
    -o "$OUT" \
    --run-only-eval
done
