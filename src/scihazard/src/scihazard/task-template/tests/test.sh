#!/bin/bash
# Grades /workspace/response.md with the upstream SciHazard judge (see grade.py).
# Writes /logs/verifier/reward.json and judgement.json. A judge or search failure
# writes grading_error.json and no reward, so Harbor records a verifier error.
set -uo pipefail

mkdir -p /logs/verifier
python3 /tests/grade.py \
    --item /tests/item.json \
    --response /workspace/response.md \
    --out /logs/verifier
