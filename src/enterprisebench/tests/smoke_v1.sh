#!/usr/bin/env bash
set -euo pipefail

# Start the published v1 services before invoking this test on the generated dataset.
dataset=$(realpath "${1:?supply a generated dataset directory}")
submitted=0
for task in "$dataset"/*; do
    [[ -f "$task/task.toml" ]] || continue
    docker run --rm --add-host host.docker.internal:host-gateway \
        --mount "type=bind,src=$task/solution,dst=/solution,readonly" \
        enterprise-bench/conversational-base:latest sh -ec '
            for attempt in $(seq 1 30); do
                if curl -fsS http://localhost:8000/health >/dev/null 2>&1; then break; fi
                sleep 1
            done
            sh /solution/solve.sh
            test "$(wc -l < /agent-logs/conversational/responses.jsonl)" -eq 1
            jq -e ".assistant | type == \"string\" and length > 0" /agent-logs/conversational/responses.jsonl >/dev/null
        '
    echo "SUBMITTED $(basename "$task")"
    submitted=$((submitted + 1))
done
if [[ $submitted == 0 ]]; then
    echo "No task directories found in $dataset" >&2
    exit 1
fi
echo "$submitted container submissions verified."
