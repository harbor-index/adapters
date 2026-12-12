#!/usr/bin/env bash
# One parity run, both sides started together.
#
#   src/last-translation/parity/run_parity.sh <run-number> [parity|sanity]
#
# Original side: parity/run_original.py -> parity-experiments/<split>-original/run_<N>
# Harbor side:   run_last-translation_parity.yaml (ltb-direct) -> jobs/<split>-run<N>
# Logs:          parity-experiments/logs/<split>-run<N>-original-<time>.log, <job name>-harbor.log
# Exit code:     0 when both sides finished; non-zero when either failed or left items unscored.
# Ctrl-C stops both sides (exit 130). Harbor can leave the trials that were starting behind:
# check `docker ps -a --filter name=ltbv1-` or the Daytona sandbox list.
# (all paths under the repository root)
#
# Environment (values are never printed):
#   OPENAI_API_KEY, OPENAI_BASE_URL   the endpoint both sides call, for the model and the judge
#   LTB_JUDGE_MODEL                   judge model (default gpt-6-luna)
#   DAYTONA_API_KEY                   for the Harbor side on Daytona
#   LTB_HARBOR_ENV=docker             run the Harbor side in local Docker instead of Daytona
#   RERUN=1                           attempt again only the items of run N that have no valid score:
#                                     the original side continues its run folder (--rerun-failed), the
#                                     Harbor side starts a retry job (<split>-run<N>-retry<K>) for the
#                                     items parity/collect_parity.py would leave unscored
#
# The model is the one run_last-translation_parity.yaml names, so both sides use the same one.
set -euo pipefail

usage() { echo "usage: $0 <run-number> [parity|sanity]" >&2; exit 2; }
[[ $# -ge 1 && $# -le 2 ]] || usage
RUN=$1
SPLIT=${2:-parity}
[[ $RUN =~ ^[1-9][0-9]*$ ]] || usage
[[ $SPLIT == parity || $SPLIT == sanity ]] || usage

ADAPTER=$(cd "$(dirname "$0")/.." && pwd)
REPO=$(cd "$ADAPTER/../.." && pwd)
CONFIG=$ADAPTER/run_last-translation_parity.yaml
IDS=$ADAPTER/parity/${SPLIT}_ids.txt
TASKS=$REPO/datasets/last-translation-$SPLIT
OUT=$REPO/parity-experiments/$SPLIT-original/run_$RUN
JOBS=$REPO/jobs
LOGS=$REPO/parity-experiments/logs
HARBOR_ENV=${LTB_HARBOR_ENV:-daytona}
export LTB_JUDGE_MODEL=${LTB_JUDGE_MODEL:-gpt-6-luna}

missing=()
for v in OPENAI_API_KEY OPENAI_BASE_URL; do [[ -n ${!v:-} ]] || missing+=("$v"); done
[[ $HARBOR_ENV != daytona || -n ${DAYTONA_API_KEY:-} ]] || missing+=(DAYTONA_API_KEY)
if (( ${#missing[@]} )); then echo "not set: ${missing[*]}" >&2; exit 2; fi

MODEL=$(sed -n 's#^ *model_name: *openai/\([^ #]*\).*#\1#p' "$CONFIG" | head -1)
[[ -n $MODEL ]] || { echo "no model_name in $CONFIG" >&2; exit 2; }

uvp() { uv run -q --project "$ADAPTER" --extra parity "$@"; }

# Tasks (kept if they exist) and the pinned data file (downloaded once, checked by sha256).
uvp last-translation --split "$SPLIT" --output-dir "$TASKS" >/dev/null
DATA=$(uvp python -c 'from last_translation.adapter import HF_REVISION, load_data; from pathlib import Path
load_data(); print(Path.home() / ".cache" / "harbor-last-translation" / HF_REVISION / "v1.json")')

mkdir -p "$LOGS" "$JOBS"
cd "$REPO"

orig_args=(--data "$DATA" --ids "$IDS" --model "$MODEL" --judge-model "$LTB_JUDGE_MODEL" --out "$OUT")
harbor_args=(-c "$CONFIG" -p "$TASKS" -o "$JOBS" -e "$HARBOR_ENV" -y)
JOB=$SPLIT-run$RUN

STAMP=$(date +%Y%m%d-%H%M%S)
if [[ ${RERUN:-0} == 1 ]]; then
  [[ -f $OUT/settings.json ]] || { echo "$OUT has no earlier run; run without RERUN first" >&2; exit 2; }
  orig_args+=(--rerun-failed)
  # Job folders of this run so far, in the order they were made.
  dirs=("$JOBS/$JOB")
  k=1
  while [[ -d $JOBS/$JOB-retry$k ]]; do dirs+=("$JOBS/$JOB-retry$k"); k=$((k + 1)); done
  for d in "${dirs[@]}"; do [[ -d $d ]] || { echo "$d does not exist; run without RERUN first" >&2; exit 2; }; done
  todo=$(uvp python - "$IDS" "${dirs[@]}" <<'EOF'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent))
from collect_parity import harbor_run
from last_translation.adapter import read_id_list
run = harbor_run([Path(d) for d in sys.argv[2:]], read_id_list(Path(sys.argv[1])))
print(" ".join(f"ltbv1-{i}" for i in run["unscored"]))
EOF
)
  if [[ -z $todo ]]; then
    echo "harbor: every item of run $RUN has a valid score; no retry job"
    harbor_args=()
  else
    JOB=$JOB-retry$k
    for t in $todo; do harbor_args+=(-i "$t"); done
    echo "harbor: retry job $JOB for $(wc -w <<<"$todo" | tr -d ' ') item(s)"
  fi
fi

echo "run $RUN ($SPLIT): model $MODEL, judge $LTB_JUDGE_MODEL, Harbor on $HARBOR_ENV; started $(date '+%F %T %Z')"
ORIG_LOG=$LOGS/$SPLIT-run$RUN-original-$STAMP.log
uvp python "$ADAPTER/parity/run_original.py" "${orig_args[@]}" >"$ORIG_LOG" 2>&1 &
orig_pid=$!
# A background job ignores Ctrl-C; stop it (and the Python under uv) when this script stops,
# so no second writer can join the run folder later.
stop_original() {
  [[ -n ${orig_pid:-} ]] || return 0
  pkill -TERM -P "$orig_pid" 2>/dev/null || true
  kill -TERM "$orig_pid" 2>/dev/null || true
}
trap stop_original EXIT
trap 'echo "interrupted. Harbor can leave the trials that were starting: Docker: docker ps -a --filter name=ltbv1-; Daytona: check the sandbox list" >&2; exit 130' INT TERM
harbor_rc=0
if (( ${#harbor_args[@]} )); then
  uvp harbor run "${harbor_args[@]}" --job-name "$JOB" >"$LOGS/$JOB-harbor.log" 2>&1 || harbor_rc=$?
fi
orig_rc=0
wait "$orig_pid" || orig_rc=$?
orig_pid=

echo "original: exit $orig_rc, $(tail -n 1 "$ORIG_LOG") (run folder $OUT, log $ORIG_LOG)"
if (( ${#harbor_args[@]} )); then
  echo "harbor:   exit $harbor_rc, job $JOBS/$JOB (log $LOGS/$JOB-harbor.log)"
fi
echo "finished $(date '+%F %T %Z'). Items without a valid score: RERUN=1 $0 $RUN $SPLIT"
# non-zero when either side failed or left items unscored
(( orig_rc == 0 && harbor_rc == 0 ))
