#!/usr/bin/env bash
# Symmetric upstream Foresight-SWE parity runner for the frozen 24-task subset.
# Requires:
#   - Pinned upstream checkout of https://github.com/shaswatpatel123/Foresight-SWE at 5c0f148228e132fb6fb2ee12e57956386ff027c1
#   - `mini-extra` installed from upstream `./minisweagent`
#   - Model API key/endpoint configured in environment
set -euo pipefail

UPSTREAM_DIR="${UPSTREAM_DIR:?Set UPSTREAM_DIR to pinned Foresight-SWE checkout (5c0f148)}"
DATASET="${DATASET:?Set DATASET to verified.jsonl (sha256 01ce9bdd...)}"
CONFIG="${CONFIG:-$UPSTREAM_DIR/minisweagent/src/minisweagent/config/extra/foresight_deepseekv4flash.yaml}"
MODEL="${MODEL:-deepseek/deepseek-v4-flash}"
OUT_BASE="${OUT_BASE:-./parity_runs/original}"
RUNS="${RUNS:-3}"
WORKERS="${WORKERS:-4}"
export QUARANTINE_BASE="${QUARANTINE_BASE:-/tmp/foresight_quarantine}"
export FORESIGHT_REUSE_ENV=1

# Frozen 24-task stratified parity subset (seed 20261101)
PARITY_IDS="aiohttp__8302-8333|argocd__28815-29350|astro__14169-54793|attrs__1401-1417|axios__10833-11029|axios__5306-5353|caddy__6232-6429|django__29725-36197|django__35782-36314|django__35892-36949|hono__1428-39410|httpx__2252-2671|mypy__16388-16713|n8n__20755-25390|numpy__12065-21860|pillow__6444-6817|sklearn__29136-34224|sqlglot__7467-7491|svelte__12810-15446|svelte__13568-14229|svelte__15000-16021|svelte__17258-17819|tomlkit__151-236|urllib3__2565-3428"

mkdir -p "$QUARANTINE_BASE" "$OUT_BASE"

for run_idx in $(seq 1 "$RUNS"); do
  OUT="$OUT_BASE/run_${run_idx}"
  echo "=== Original parity run ${run_idx}/${RUNS} -> ${OUT} ==="
  mini-extra foresight \
    --subset "$DATASET" \
    --filter-ids "$PARITY_IDS" \
    --config "$CONFIG" \
    --model "$MODEL" \
    --environment-class foresightDocker \
    --workers "$WORKERS" \
    -o "$OUT"
  mini-extra foresight \
    --subset "$DATASET" \
    --filter-ids "$PARITY_IDS" \
    --config "$CONFIG" \
    --model "$MODEL" \
    --environment-class foresightDocker \
    --workers "$WORKERS" \
    -o "$OUT" \
    --run-only-eval
done
