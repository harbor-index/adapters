#!/bin/bash
# Verifier entry point. A reward of 0 is written first, over whatever is there, to both reward
# files: reward.json holds every metric; reward.txt has the reward alone.
# verify.py replaces them with the rewards of a missing answer before it reads what was handed in,
# and with the score at the end. When verify.py fails or is stopped, the rewards written so far
# stay and grader_fault.txt says why, which tells a fault of the grader from an answer that
# scored 0. The limit is a backstop: every execution has its own.
mkdir -p /logs/verifier
rm -f /logs/verifier/details.json /logs/verifier/grader_fault.txt
echo '{"reward": 0.0}' > /logs/verifier/reward.json
echo 0.0 > /logs/verifier/reward.txt
export TMPDIR=/var/lib/trialagentbench/tmp
cd /
/usr/bin/timeout --kill-after=30 {grader_timeout_sec} /usr/local/bin/python -B -I /tests/verify.py
status=$?
if [ "$status" -ne 0 ] && [ ! -e /logs/verifier/grader_fault.txt ]; then
  echo "verify.py ended with status $status; the trial keeps the rewards written before it read the hand-in." > /logs/verifier/grader_fault.txt
fi
exit "$status"
