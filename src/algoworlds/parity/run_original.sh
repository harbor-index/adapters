#!/usr/bin/env bash
# Original side of parity: upstream `algoworlds evaluate` on the 36-world parity
# subset, then score every world with upstream's own `score_decision`.
#
# Upstream only scores complete 240-world trials, so a subset run ends with
# status `completed_subset` and no score; score_original.py fills that in.
#
#   parity/run_original.sh /path/to/AlgoWorlds parity/model-config.json results/original-run1 [concurrency]
#
# --max-turns 128 and the 1200 s per-request timeout match the Harbor parity
# agent's defaults; concurrency defaults to 4, as n_concurrent_trials does on
# the Harbor side.
#
# Run it from an environment where upstream is installed (`pip install -e .`
# in the AlgoWorlds checkout at the pinned commit) together with the pinned
# model SDKs: `pip install openai==2.54.0 anthropic==0.125.0`.
# Infrastructure errors block upstream's run; rerun the same command (it
# resumes) until none remain.
set -euo pipefail
REPO=$(cd "$1" && pwd); CONFIG=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
RESULTS=$(mkdir -p "$3" && cd "$3" && pwd); CONCURRENCY=${4:-4}
HERE=$(cd "$(dirname "$0")" && pwd)
PINNED=79ecea5c68842fc4f9716e82b94081f87d278aba
[ "$(git -C "$REPO" rev-parse HEAD)" = "$PINNED" ] || { echo "AlgoWorlds checkout is not at $PINNED" >&2; exit 2; }

# The model SDKs must match the Harbor side (parity_agent/algoworlds_llm_agent.py
# installs exactly these), since retries and other client defaults vary by version.
python3 - <<'PYEOF'
import importlib.metadata as md, sys
# The interpreter must be the one with upstream installed (score_original.py
# runs with it after the paid run).
try:
    import algoworlds.evaluate  # noqa: F401
    from algoworlds import score_decision  # noqa: F401
except ImportError as exc:
    sys.exit(f"python3 on PATH cannot import upstream algoworlds ({exc}); activate its environment")
want = {"openai": "2.54.0", "anthropic": "0.125.0"}
bad = []
for name, version in want.items():
    try:
        have = md.version(name)
    except md.PackageNotFoundError:
        have = None
    if have != version:
        bad.append(f"{name}=={version} (found {have})")
if bad:
    sys.exit("install the pinned SDKs first: pip install " + " ".join(b.split(" ")[0] for b in bad)
             + "\nmismatched: " + ", ".join(bad))
PYEOF

args=()
while read -r world; do args+=(--algorithmic-world "$world"); done < <(python3 "$HERE/parity_worlds.py")
resume=()
[ -f "$RESULTS/run.json" ] && resume=(--resume)
cd "$REPO"
# Exit 1 means some worlds hit infrastructure errors (upstream "blocked") or
# the run crashed: still score, which reports blocked or missing worlds so the
# run can be resumed (archive the failed attempt's worlds/ first). Anything else
# (bad config, manifest or resume mismatch) aborts.
set +e
algoworlds evaluate --model-config "$CONFIG" --results-dir "$RESULTS" \
    --max-turns 128 --timeout 1200 --concurrency "$CONCURRENCY" ${resume[@]+"${resume[@]}"} "${args[@]}"
status=$?
set -e
if [ "$status" -ne 0 ] && [ "$status" -ne 1 ]; then
    echo "algoworlds evaluate failed with exit code $status" >&2
    exit "$status"
fi
python3 "$HERE/score_original.py" "$RESULTS"
