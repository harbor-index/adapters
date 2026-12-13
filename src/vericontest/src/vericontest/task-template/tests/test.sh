#!/bin/bash
# Scores /workspace/solution.rs with VeriContest's own ProofGen checks:
# lynette compare against the original code_spec.rs, then Verus.
set -uo pipefail

mkdir -p /logs/verifier
python3 /tests/score_proofgen.py \
    --original /tests/code_spec.rs \
    --candidate /workspace/solution.rs \
    --toolchain-manifest /tests/toolchain.sha256 \
    --result /logs/verifier/result.json
status=$?

if [ "$status" -eq 0 ]; then
    echo 1 > /logs/verifier/reward.txt
else
    echo 0 > /logs/verifier/reward.txt
fi
exit "$status"
