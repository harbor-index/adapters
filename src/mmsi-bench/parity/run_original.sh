#!/usr/bin/env bash
# Run the official harness on all 1,000 MMSI-Bench questions with an OpenAI model.
# Usage: run_original.sh <workdir from setup_original.sh> <model> <output dir>
# Needs OPENAI_API_KEY (the harness requires it to start with "sk-"). For an
# endpoint other than OpenAI, set OPENAI_API_BASE to its full chat-completions
# URL, e.g. https://host/v1/chat/completions.
set -euo pipefail
WORKDIR=$(realpath "$1")
MODEL=$2
OUT=$(realpath -m "$3")
: "${OPENAI_API_KEY:?Set OPENAI_API_KEY}"
mkdir -p "$OUT"
cd "$WORKDIR/mmsi-bench"
LMUData="$WORKDIR/LMUData" "$WORKDIR/venv/bin/python" run.py \
    --data MMSI_Bench --model "$MODEL" --work-dir "$OUT" --api-nproc 8
