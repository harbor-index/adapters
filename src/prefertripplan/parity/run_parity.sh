#!/bin/bash
# Run one side of the parity experiment once.
#
#   python parity/prepare.py "$PTP_WORK"
#   uv run prefertripplan --split parity --output-dir "$PTP_WORK/tasks"
#   parity/run_parity.sh original 1      # then 2 and 3
#   parity/run_parity.sh harbor 1        # then 2 and 3
#   python parity/compare.py "$PTP_WORK"
#
# Both sides use the upstream agent loop with the same model, endpoint and limits:
#   PTP_WORK      working directory         PTP_MODEL     model name at the endpoint
#   PTP_BASE_URL  OpenAI-compatible URL     PTP_API_KEY   key for it
# Optional: PTP_MAX_TOKENS, PTP_REQUEST_TIMEOUT (upstream stops a task after 9 times this) and
# PTP_AGENT_TIMEOUT_MULTIPLIER, which must keep Harbor's 1800 s limit above that.
# Needs: harbor, openai, datasets, "pyarrow<22", numpy 1.26.4, pandas 2.2.3,
# requests, tqdm, gradio.
set -euo pipefail
side=$1 run=$2
here=$(cd "$(dirname "$0")" && pwd)
: "${PTP_WORK:?}" "${PTP_MODEL:?}" "${PTP_BASE_URL:?}" "${PTP_API_KEY:?}"
export PTP_WORK PTP_MODEL PTP_BASE_URL PTP_API_KEY
export PTP_MAX_TOKENS=${PTP_MAX_TOKENS:-4096} PTP_REQUEST_TIMEOUT=${PTP_REQUEST_TIMEOUT:-120}
workers=${PTP_WORKERS:-4}
out=$PTP_WORK/runs/$side-$run
if [ -e "$out" ]; then echo "$out exists; runs are never overwritten" >&2; exit 1; fi
mkdir -p "$PTP_WORK/runs"

case $side in
original)
    mkdir "$out" && cd "$PTP_WORK/upstream"
    OPENROUTER_API_KEY=$PTP_API_KEY python plan-generation/agentic/run_agentic.py \
        --backend openrouter --openrouter-base-url "$PTP_BASE_URL" --model "$PTP_MODEL" \
        --dataset "$PTP_WORK/dataset" --split test --workers "$workers" \
        --max-tokens "$PTP_MAX_TOKENS" --request-timeout "$PTP_REQUEST_TIMEOUT" \
        --out "$out/plans.jsonl" --cache "$out/cache.jsonl" --traj "$out/trajectories.jsonl"
    python evaluation/convert_plans.py --in "$out/plans.jsonl" --out "$out/structured.jsonl"
    python evaluation/eval.py --dataset "$PTP_WORK/dataset" --split test \
        --plan-file "$out/structured.jsonl" --out "$out/details.jsonl" \
        --out-summary "$out/summary.txt"
    ;;
harbor)
    PYTHONPATH=$here${PYTHONPATH:+:$PYTHONPATH} harbor run -p "$PTP_WORK/tasks" \
        -a ptp_agent:PreferTripPlanAgent -m "$PTP_MODEL" \
        --agent-timeout-multiplier "${PTP_AGENT_TIMEOUT_MULTIPLIER:-1}" \
        -n "$workers" -o "$PTP_WORK/runs" --job-name "harbor-$run" -y
    ;;
*) echo "side must be original or harbor" >&2; exit 1 ;;
esac
