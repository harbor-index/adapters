#!/bin/bash
set -euo pipefail
umask 077
code="$(cd "$(dirname "$0")" && pwd)"
cd "${REFSPATIAL_WORK:?Set REFSPATIAL_WORK to the absolute path passed to prepare.py}"
export REFSPATIAL_WORK="$PWD"
export PYTHONPATH="$code"
export PYTHONDONTWRITEBYTECODE=1
export LITELLM_LOCAL_MODEL_COST_MAP=True
stage="$1"
case "$stage" in
  audit) python -c 'from ds_harbor import DeepSeekPoint; assert not DeepSeekPoint.__abstractmethods__; print(DeepSeekPoint.name())'
         exec python "$code/ds_eval.py" audit ;;
  pilot) tasks=tasks/pilot-5 ;;
  r1) tasks=tasks/candidate-20; test -s runs/pilot/comparison.json ;;
  r2) tasks=tasks/candidate-20; test -s runs/r1/comparison.json ;;
  r3) tasks=tasks/candidate-20; test -s runs/r2/comparison.json ;;
  *) exit 2 ;;
esac
test ! -e paused
test ! -e "jobs/deepseek-$stage"
test ! -e "runs/$stage"
python "$code/ds_eval.py" audit
python -c 'from ds_transport import read_key,verify; verify(read_key())'
export REFSPATIAL_DEEPSEEK_STAGE="$stage"
mkdir -p runs logs
mkdir "runs/$stage"
python "$code/ds_eval.py" original "$stage" >"logs/deepseek-$stage-original.log" 2>&1 &
pid=$!
h=0
concurrency=10
if [ "$stage" = pilot ]; then concurrency=3; fi
harbor run -p "$tasks" -a ds_harbor:DeepSeekPoint -m deepseek/deepseek-flash -n "$concurrency" -k 1 --max-retries 0 -q --job-name "deepseek-$stage" >"logs/deepseek-$stage.log" 2>&1 || h=$?
o=0
wait "$pid" || o=$?
echo "original exit=$o harbor exit=$h"
test "$o" = 0
test "$h" = 0
python "$code/ds_eval.py" collect "$stage"
