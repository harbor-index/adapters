#!/bin/bash
set -euo pipefail
cd /workspace
# The upstream judge writes /logs/verifier/reward.txt.
python -m utils.test_helpers
