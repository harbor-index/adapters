#!/bin/bash
set -euo pipefail

# Verifier writes /logs/verifier/reward.json (multi-metric TestPrism scores)
# and /logs/verifier/reward.txt (scalar JSF reward: 0 or 1).
exec /opt/testprism/.venv/bin/python /tests/replay.py
