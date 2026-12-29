#!/bin/bash
# Grades /app/answer.txt against the reference letter in task_data.json.
#
# verify.py writes the reward (1 for the correct letter, otherwise 0) for every
# possible answer file, including a missing, empty, unreadable or oversized one.
# It exits without a reward only if the verifier itself is broken (for example
# task_data.json is missing), which Harbor reports as a verifier error.
set -uo pipefail

mkdir -p /logs/verifier

exec /usr/local/bin/python3 -I /tests/verify.py \
    --task-data /tests/task_data.json \
    --answer /app/answer.txt \
    --reward-file /logs/verifier/reward.txt \
    --details-file /logs/verifier/result.json
