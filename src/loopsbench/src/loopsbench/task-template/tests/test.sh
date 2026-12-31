#!/bin/bash
# Mirrors LoopsBench's TestRunner (loopsbench/harness/test_runner.py): the agent's
# /workspace arrives here as a single archive in a fresh copy of the task image,
# the task's tests are at /tests and run-tests.sh is staged at /task-assets.
set -eu

mkdir -p /logs/verifier /task-assets
# Stage harness files outside /tests so /tests holds exactly the upstream tests.
mv /tests/_loopsbench /task-assets/_loopsbench
cp /task-assets/_loopsbench/run-tests.sh /task-assets/run-tests.sh
if [ -d /task-assets/_loopsbench/base ]; then
  mv /task-assets/_loopsbench/base /task-assets/base
fi

mkdir -p /workspace
python3 /task-assets/_loopsbench/workspace_snapshot.py /tmp/loopsbench-workspace.tar.gz /workspace
cd /workspace
export REPO_DIR=/workspace
export TEST_DIR=/tests
export UNIT_TEST_DIR=/tests
export REPO_DIR_OVERRIDE=/workspace
export SEGPIPE_BASE_ROOT=/task-assets/base
{extra_env}
# Keep workspace transport outside the upstream test budget. Git and the test
# runner share one deadline. The grader consumes the subprocess output directly.
python3 -I /task-assets/_loopsbench/loopsbench_grade.py /logs/verifier \
  {test_timeout_sec} bash -c '
(git init -q 2>/dev/null; git add -A 2>/dev/null; \
  git -c core.hooksPath=/dev/null -c user.email=b@b -c user.name=b commit -q -m snap --allow-empty >/dev/null 2>&1) || true
exec bash /task-assets/run-tests.sh
'
test -s /logs/verifier/reward.txt
