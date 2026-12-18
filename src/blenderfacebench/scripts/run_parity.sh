#!/usr/bin/env bash
# One paired round through the original benchmark's Codex Responses gateway.
# Single-task Codex example after generating --split parity and starting the
# upstream gateway. ADAPTED must be absolute. run_agents.sh adds only the
# gateway host to extra_allowed_hosts during the no-network agent phase.
# (cd "$BFB_ROOT" && AGENTS=codex MODEL=deepseek-v41-flash PROFILE=deepseek-v41-flash \
#   MAX_MODEL_LEN=131072 CODEX_COMPACT_LIMIT=64000 AGENT_TIMEOUT_MULTIPLIER=1 \
#   DATASET="$ADAPTED" TASKS=easy-ict-000 CONCURRENCY=1 \
#   JOB_NAME="bfb-probe-$(date +%Y%m%d-%H%M%S)" bash scripts/run_agents.sh)
#
# Review both jobs before advancing. Keep every attempt on both sides. After
# diagnosis, rerun a confirmed infrastructure/grader failure at most once,
# without replacing valid trials; stop on recurrence or ambiguity. Never retry
# low scores, missing/invalid model outputs or valid full-budget deadlines.
set -euo pipefail
if [[ $# != 1 || ! $1 =~ ^(sanity|[123])$ ]]; then
    echo "Usage: bash scripts/run_parity.sh <sanity|1|2|3>" >&2
    exit 2
fi
: "${BFB_ROOT:?Set BFB_ROOT to the upstream checkout}"
: "${PREFIX:?Set a fresh experiment prefix}"
[[ $PREFIX =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]*$ ]] || { echo "Invalid PREFIX" >&2; exit 2; }
original=$(realpath -e "${ORIGINAL:?Set ORIGINAL to the original parity tasks}")
adapted=$(realpath -e "${ADAPTED:?Set ADAPTED to the adapter parity tasks}")
cd "$BFB_ROOT"

# TASKS="" selects the entire directory. Check both before starting either job.
for dataset in "$original" "$adapted"; do
    tasks=("$dataset"/*/task.toml)
    if (( ${#tasks[@]} != 10 )); then
        echo "Expected exactly 10 parity tasks in $dataset" >&2
        exit 1
    fi
done
for id in {000..090..10}; do
    if [[ ! -f "$original/ict_$id/task.toml" || ! -f "$adapted/easy-ict-$id/task.toml" ]]; then
        echo "Missing parity pair for ict_$id" >&2
        exit 1
    fi
    # Older parity directories have the right names but no Codex installation.
    dockerfile="$adapted/easy-ict-$id/environment/Dockerfile"
    if ! grep -Fq 'FROM localhost/blenderfacebench-runtime/agent:5.2.1-codex-0.162.1' "$dockerfile" &&
       ! grep -Fq '@openai/codex@0.162.1' "$dockerfile"; then
        echo "Regenerate --split parity with Codex 0.162.1: $dockerfile" >&2
        exit 1
    fi
done

# Keep the five-pair sanity check out of the three scored rounds.
left=() right=()
if [[ $1 == sanity ]]; then
    for id in {000..080..20}; do
        left+=("ict_$id")
        right+=("easy-ict-$id")
    done
fi
for side in o h; do
    if [[ -e "jobs/$PREFIX-$side$1" ]]; then
        echo "Job already exists: $PREFIX-$side$1. Inspect it before resuming upstream." >&2
        exit 1
    fi
done

export AGENTS=codex MODEL=deepseek-v41-flash PROFILE=deepseek-v41-flash
export MAX_MODEL_LEN=131072 CODEX_COMPACT_LIMIT=64000 AGENT_TIMEOUT_MULTIPLIER=1
TASKS="${left[*]}" DATASET="$original" JOB_NAME="$PREFIX-o$1" bash scripts/run_agents.sh
TASKS="${right[*]}" DATASET="$adapted" JOB_NAME="$PREFIX-h$1" bash scripts/run_agents.sh
