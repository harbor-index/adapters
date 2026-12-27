#!/usr/bin/env bash
# A single, explicit round on a single side. No model requests in prepare mode.
set -euo pipefail
cd "$(dirname "$0")"
root="$(pwd -P)"
tasks="$root/datasets/roboescape-parity"
runner=(uv run --python 3.12 --with 'harbor==0.28.0')
if [[ "${1:-}" == prepare && $# == 1 ]]; then
    opts=()
    if [[ -n "${ROBOESCAPE_DATA:-}" ]]; then
        opts+=(--data-dir "$ROBOESCAPE_DATA")
    fi
    uv run --python 3.12 roboescape --output-dir "$tasks" --split parity "${opts[@]}"
    docker build -f Dockerfile.shell -t roboescape-shell:0.1.0 .
    exit 0
fi
if [[ $# -lt 2 || $# -gt 3 || ! "$1" =~ ^(original|harbor)$ || ! "$2" =~ ^(pilot|r1|r2)$ ||
      ( $# == 3 && ! "${3:-}" =~ ^--(plan|resume)$ ) ]]; then
    echo 'Usage: bash reproduce.sh prepare | {original|harbor} {pilot|r1|r2} [--plan|--resume]' >&2
    exit 2
fi
side="$1"
round="$2"
out="$root/runs/$round/$side"
if [[ $# == 3 ]]; then
    # Validate the entire round before starting any replacement. Never infer
    # from a missing reward that an attempt can safely be discarded.
    plan=$(uv run --offline --python 3.12 python -m roboescape.recovery "$out" "$3")
    if [[ "$3" == --plan || -z "$plan" ]]; then
        printf '%s\n' "${plan:-Round complete.}"
        exit 0
    fi
    mapfile -t levels <<< "$plan"
else
    levels=(gen-602-0000 gen-631-0000 gen-632-0000 gen-608-0000 gen-605-0000)
fi
[[ "${OMNI_KIT_ACCEPT_EULA:-}" == YES ]] || { echo 'Confirm Isaac Sim terms first.' >&2; exit 2; }
[[ -n "${OPENAI_API_KEY:-}" ]] || { echo 'Set the API key on the host only.' >&2; exit 2; }
[[ -d "$tasks" ]] || { echo 'Run prepare first.' >&2; exit 2; }
[[ "$(id -u)" != 0 ]] || { echo 'Use a non-root Docker user on the host.' >&2; exit 2; }
docker image inspect roboescape-shell:0.1.0 >/dev/null
if [[ $# == 2 ]]; then
    mkdir -p "$(dirname "$out")"
    mkdir "$out"
fi
container=""
stop_simulator() {
    if [[ -n "$container" ]]; then
        docker stop -t 10 "$container" >/dev/null || true
        container=""
    fi
}
trap stop_simulator EXIT
for level in "${levels[@]}"; do
    [[ ! -e "$out/$level" && ! -L "$out/$level" ]] || exit 1
    task="$tasks/roboescape-$level"
    input="$task/environment/level/$level.yaml"
    test -s "$input"
    if [[ "$side" == original ]]; then
        # Only the level, simulator and upstream sources enter this environment.
        image="roboescape-native:$level"
        docker build -t "$image" "$task/environment"
        container=$(docker run --detach --rm --gpus 1 --network none --shm-size=8g \
            --env OMNI_KIT_ACCEPT_EULA --env HOME=/home/simulator \
            --mount "type=bind,src=$task/environment/level,dst=/opt/roboescape/data/levels/basic,readonly" \
            "$image" sleep infinity)
        "${runner[@]}" python -m roboescape.native --container "$container" \
            --level "$level" --output "$out/$level"
        stop_simulator
    else
        "${runner[@]}" harbor run -p "$task" -a roboescape.agent:Sol \
            -m openai/gpt-6.2-sol -n 1 -k 1 --max-retries 0 \
            --jobs-dir "$out" --job-name "$level"
        "${runner[@]}" python - "$out/$level" <<'PY'
from pathlib import Path
import json
import sys
trial, = Path(sys.argv[1]).glob("*/result.json")
result = json.loads(trial.read_bytes())
if not result.get("reward_valid") or result.get("exception_info"):
    raise RuntimeError("Check the incomplete Harbor trial before continuing.")
print("Harbor reward", result["verifier_result"]["rewards"]["reward"])
PY
    fi
done
