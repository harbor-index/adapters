#!/bin/bash
# Scores /workspace/response.txt with the unmodified upstream AgentIF evaluator.
# agentif_verify.py writes /logs/verifier/reward.json on success. On a judge failure it
# writes no reward and exits non-zero, so Harbor records an evaluation error, not a score.
set -uo pipefail
mkdir -p /logs/verifier
exec python3 /tests/agentif_verify.py
