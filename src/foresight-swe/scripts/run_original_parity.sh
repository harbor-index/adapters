#!/usr/bin/env bash
# Symmetric upstream Foresight-SWE parity runner for the frozen 24-task subset.
# Uses native Codex CLI (`--agent-backend codex`) so the exact same CLI agent,
# npm version, model, reasoning_effort, timeout (5400s), and verbatim prompt
# (`CLIAgent.cli_instance_template` == Harbor `instruction.md`) run on both sides.
#
# Requires:
#   - Pinned upstream checkout of https://github.com/shaswatpatel123/Foresight-SWE
#     at 5c0f148228e132fb6fb2ee12e57956386ff027c1 (`mini-extra` installed)
#   - OPENAI_API_KEY (and optional OPENAI_BASE_URL) exported in environment
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PINNED_UPSTREAM_COMMIT="5c0f148228e132fb6fb2ee12e57956386ff027c1"
UPSTREAM_DIR="${UPSTREAM_DIR:-}"
DATASET="${DATASET:?Set DATASET to verified.jsonl (sha256 01ce9bdd...)}"
CONFIG="${CONFIG:-$SCRIPT_DIR/foresight_codex_parity.yaml}"
MODEL="${MODEL:-gpt-5-mini}"
CODEX_VERSION="${CODEX_VERSION:-0.114.0}"
REASONING_EFFORT="${REASONING_EFFORT:-high}"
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

# Frozen 24-task stratified parity subset (seed 20261101)
PARITY_IDS="aiohttp__8302-8333|argocd__28815-29350|astro__14169-54793|attrs__1401-1417|axios__10833-11029|axios__5306-5353|caddy__6232-6429|django__29725-36197|django__35782-36314|django__35892-36949|hono__1428-39410|httpx__2252-2671|mypy__16388-16713|n8n__20755-25390|numpy__12065-21860|pillow__6444-6817|sklearn__29136-34224|sqlglot__7467-7491|svelte__12810-15446|svelte__13568-14229|svelte__15000-16021|svelte__17258-17819|tomlkit__151-236|urllib3__2565-3428"

mkdir -p "$QUARANTINE_BASE" "$OUT_BASE"

# Render a temporary .yaml config (upstream get_config_path() requires .yaml suffix)
TMP_CFG_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_CFG_DIR"' EXIT
RENDERED_CFG="$TMP_CFG_DIR/foresight_codex_parity.yaml"
sed \
  -e "s|^  cli_model:.*|  cli_model: \"${MODEL}\"|" \
  -e "s|^  cli_version:.*|  cli_version: \"${CODEX_VERSION}\"|" \
  -e "s|model_reasoning_effort=\"[^\"]*\"|model_reasoning_effort=\"${REASONING_EFFORT}\"|" \
  "$CONFIG" > "$RENDERED_CFG"

for run_idx in $(seq 1 "$RUNS"); do
  OUT="$OUT_BASE/run_${run_idx}"
  echo "=== Original parity run ${run_idx}/${RUNS} (codex@${CODEX_VERSION}, model=${MODEL}, effort=${REASONING_EFFORT}) -> ${OUT} ==="
  mini-extra foresight \
    --subset "$DATASET" \
    --filter-ids "$PARITY_IDS" \
    --agent-backend codex \
    --config "$RENDERED_CFG" \
    --environment-class foresightDocker \
    --workers "$WORKERS" \
    -o "$OUT"
  mini-extra foresight \
    --subset "$DATASET" \
    --filter-ids "$PARITY_IDS" \
    --agent-backend codex \
    --config "$RENDERED_CFG" \
    --environment-class foresightDocker \
    --workers "$WORKERS" \
    -o "$OUT" \
    --run-only-eval
done
