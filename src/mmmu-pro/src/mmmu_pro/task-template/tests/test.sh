#!/bin/bash
set -uo pipefail

mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json

python3 -I /tests/evaluate.py
status=$?
if [ $status -ne 0 ]; then
    echo "Verifier failed with exit code $status" >&2
    exit $status
fi
if [ ! -s /logs/verifier/reward.txt ]; then
    echo "evaluate.py did not write /logs/verifier/reward.txt" >&2
    exit 1
fi
