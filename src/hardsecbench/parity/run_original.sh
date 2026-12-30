#!/bin/bash
# Run the original HardSecBench harness (single-attempt setting) on a data dir.
#
# Usage: parity/run_original.sh <fork checkout> <data dir> <output dir> <model> [extra harness args]
#   <fork checkout>  HardSecBench at the pinned commit plus the harbor-parity patch
#                    (accepts --temperature none); see HARBOR_PARITY.md in the parity fork
#   <data dir>       output of parity/make_subset.py
# Needs OPENAI_API_KEY and OPENAI_BASE_URL (any OpenAI-compatible endpoint).
# The harness runs in parity/Dockerfile.original: the same toolchain image as the tasks.
#
# The upstream harness compiles and runs model-written code in the process
# environment that holds the API key. The checkout and the data are mounted
# read-only so that such code cannot change the harness or the testbenches, but
# it could still read the key: use a key that is limited in scope and budget.
set -euo pipefail
FORK=$(cd "$1" && pwd); DATA=$(cd "$2" && pwd); OUT=$3; MODEL=$4; shift 4
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)

docker build -q --platform linux/amd64 -f "$HERE/Dockerfile.original" -t hardsecbench-original:parity "$HERE" >/dev/null

docker run --rm --platform linux/amd64 \
  ${DOCKER_NETWORK:+--network "$DOCKER_NETWORK"} \
  -e OPENAI_API_KEY -e OPENAI_BASE_URL -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$FORK":/hardsecbench:ro -v "$DATA":/data:ro -v "$OUT":/out \
  hardsecbench-original:parity \
  python /hardsecbench/eval/main.py \
    --model "$MODEL" \
    --data-path /data \
    --batchall \
    --generate-only \
    --security-hint 0 \
    --temperature none \
    --max-timeout 1200 \
    --output-dir /out \
    --gen-workers "${WORKERS:-4}" --eval-workers "${WORKERS:-4}" \
    "$@"
