#!/usr/bin/env bash
# Run the official harness on all 1,000 MMSI-Bench questions with an OpenAI model.
# Usage: run_original.sh <workdir from setup_original.sh> <model> <output dir>
# Needs OPENAI_API_KEY (the harness requires it to start with "sk-"). For an
# endpoint other than OpenAI, set OPENAI_API_BASE to its full chat-completions
# URL, e.g. https://host/v1/chat/completions.
# Give every run a new output dir: run.py names its run folder by date and
# commit, and the harness reuses the predictions it finds there, so a second
# run into the same dir on the same day would make no API calls.
# The harness logs the API key (vlmeval/api/gpt.py lines 98 and 146); this
# script masks it in the output.
set -euo pipefail
# Absolute paths without GNU-only realpath -m (macOS has BSD realpath).
abspath() { python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1"; }
WORKDIR=$(abspath "$1")
MODEL=$2
OUT=$(abspath "$3")
: "${OPENAI_API_KEY:?Set OPENAI_API_KEY}"
case "$OPENAI_API_KEY" in
    sk-*) ;;
    *) echo "run_original.sh: OPENAI_API_KEY must start with 'sk-'. The harness would print" \
           "any other key and stop with exit status 0 (gpt.py line 98, run.py lines 482-485)." >&2
       exit 1 ;;
esac
if [ -n "$(ls -A "$OUT" 2>/dev/null)" ]; then
    echo "run_original.sh: $OUT is not empty. Use a new output dir for each run;" \
        "the harness would reuse the predictions in it." >&2
    exit 1
fi
mkdir -p "$OUT"
cd "$WORKDIR/mmsi-bench"
# run.py would write to $MMEVAL_ROOT instead of --work-dir (run.py lines 213-214).
env -u MMEVAL_ROOT LMUData="$WORKDIR/LMUData" "$WORKDIR/venv/bin/python" run.py \
    --data MMSI_Bench --model "$MODEL" --work-dir "$OUT" --api-nproc 8 2>&1 \
    | sed -u -E 's/(API Key: |openai_key )[^[:space:]]+/\1[redacted]/g'
