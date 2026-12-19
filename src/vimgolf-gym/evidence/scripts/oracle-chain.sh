#!/bin/bash
# Full re-run after the positive-control fix: every artifact from one tree.
set -u
export PATH="$HOME/.local/bin:$PATH"
cd ~/vimgolf-work
STAMP=$(date +%Y%m%d-%H%M%S)
echo "PREREGISTERED tasks=313 oracle_mean_reward=1.000 exceptions=0 per_task_assertions_failed=0 isolation_assertions_failed=0 selftests=19_run_1_skipped_0_failed"
echo "source_grade_sha256 $(sha256sum ~/vimgolf-adapter/src/vimgolf_gym/grade.py | cut -c1-64)"
echo "source_test_grading_sha256 $(sha256sum ~/vimgolf-adapter/test_grading.py | cut -c1-64)"

echo "=== 1/6 regenerate tasks ==="
rm -rf datasets/vimgolf-gym
PYTHONPATH=$HOME/vimgolf-adapter/src python3 -m vimgolf_gym.main \
  --output-dir "$HOME/vimgolf-work/datasets/vimgolf-gym" --overwrite \
  --challenges-dir "$HOME/vimgolf-work/corpus/challenges" 2>&1 | tail -1
echo "task_dirs=$(ls datasets/vimgolf-gym | wc -l)"
echo "dataset_tree $(cd datasets/vimgolf-gym && find . -type f | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -c1-64)"
echo "distinct_grade_sha256_in_dataset $(sha256sum datasets/vimgolf-gym/*/tests/grade.py | cut -c1-64 | sort -u | tr '\n' ' ')"

echo "=== 2/6 identity leak check ==="
python3 ~/vimgolf-adapter/check_no_identity_leak.py datasets/vimgolf-gym > logs/leakcheck-chain8-$STAMP.log 2>&1
status=$?; cat logs/leakcheck-chain8-$STAMP.log
if [ $status -ne 0 ]; then echo "ABORT: leakcheck exit=$status"; exit 1; fi

echo "=== 3/6 full oracle run ==="
BEFORE=$(ls -d jobs/* | sort | tail -1)
harbor run -c ~/vimgolf-adapter/vimgolf-gym.yaml > logs/oracle-chain8-$STAMP.log 2>&1
echo "oracle exit=$?"
JOB=$(ls -d jobs/* | sort | tail -1)
if [ "$JOB" = "$BEFORE" ]; then echo "ABORT: no new job directory"; exit 1; fi
echo "job=$JOB"
tr "\r" "\n" < logs/oracle-chain8-$STAMP.log | grep -vE "^\s*$" | tail -16

echo "=== 4/6 per-task verification, scoped to $JOB ==="
python3 verify-job.py "$JOB" 313 > logs/oracle-per-task-chain8-$STAMP.json 2> logs/oracle-verify-chain8-$STAMP.log
status=$?; cat logs/oracle-verify-chain8-$STAMP.log
if [ $status -ne 0 ]; then echo "ABORT: per-task verification exit=$status"; exit 1; fi

echo "=== 5/6 isolation checks A-G ==="
./isolation-checks.sh > logs/isolation-checks-chain8-$STAMP.log 2>&1
status=$?; grep -E "^(ASSERTIONS|PASS|FAIL|ISOLATION|grade_sha256|fixture)" logs/isolation-checks-chain8-$STAMP.log
if [ $status -ne 0 ]; then echo "ABORT: isolation checks exit=$status"; exit 1; fi

echo "=== 6/6 self-tests in the task image ==="
{ echo "image vimgolf-base:local"
  echo "test_grading_sha256 $(sha256sum ~/vimgolf-adapter/test_grading.py | cut -c1-64)"
  echo "grade_sha256 $(sha256sum ~/vimgolf-adapter/src/vimgolf_gym/grade.py | cut -c1-64)"
  docker run --rm -v "$HOME/vimgolf-adapter:/adapter-ro:ro" vimgolf-base:local bash -c \
    "cp -r /adapter-ro /adapter && cd /adapter && python3 -m unittest test_grading -v 2>&1; echo unittest_exit=\$?"
} > logs/selftests-chain8-$STAMP.log 2>&1
tail -4 logs/selftests-chain8-$STAMP.log
if ! grep -q "unittest_exit=0" logs/selftests-chain8-$STAMP.log; then echo "ABORT: self-tests failed"; exit 1; fi

echo "STAMP=$STAMP"
echo "=== CHAIN DONE ==="
