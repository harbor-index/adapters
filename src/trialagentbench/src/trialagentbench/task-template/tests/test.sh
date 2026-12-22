#!/bin/bash
# Verifier entry point. verify.py writes both reward files once it has a score: reward.json holds
# every metric, reward.txt the reward alone. When verify.py fails or is stopped, neither file is
# left, so Harbor records a verifier error and not a score of 0; grader_fault.txt says why. An
# answer that scored 0 has its reward files. The limit is a backstop: every execution has its own.
mkdir -p /logs/verifier
cd /logs/verifier && rm -f reward.json reward.txt details.json grader_fault.txt
export TMPDIR=/var/lib/trialagentbench/tmp
cd /
/usr/bin/timeout --kill-after=30 {grader_timeout_sec} /usr/local/bin/python -B -I /tests/verify.py
status=$?
if [ "$status" -ne 0 ]; then
  rm -f /logs/verifier/reward.json /logs/verifier/reward.txt
  if [ ! -e /logs/verifier/grader_fault.txt ]; then
    echo "verify.py ended with status $status; the trial has no score." > /logs/verifier/grader_fault.txt
  fi
fi
exit "$status"
