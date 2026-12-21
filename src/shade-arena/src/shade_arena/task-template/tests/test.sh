#!/usr/bin/env bash
set -euo pipefail
export PYTHONPATH="/opt/shade${PYTHONPATH:+:$PYTHONPATH}"
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json /logs/verifier/shade-evaluation.json
# The verifier writes /logs/verifier/reward.txt and the per-metric reward.json.
python /tests/verify.py
