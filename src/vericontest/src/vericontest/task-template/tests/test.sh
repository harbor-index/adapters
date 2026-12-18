#!/bin/bash
# Scores /workspace/solution.rs with VeriContest's own ProofGen checks:
# lynette compare against the original code_spec.rs, then Verus.
#
# Runs in the separate verifier container (tests/Dockerfile). The only file
# that comes from the agent is /workspace/solution.rs.
set -uo pipefail

# Set PATH here: some providers do not pass the image's ENV to exec.
export RUSTUP_HOME=/opt/rustup CARGO_HOME=/opt/cargo
export PATH=/opt/cargo/bin:/usr/local/bin:/usr/bin:/bin

mkdir -p /logs/verifier
/usr/bin/python3 /tests/score_proofgen.py \
    --original "/opt/vericontest/benchmarks/verus/problems/${VERICONTEST_PROBLEM_ID:?}/code_spec.rs" \
    --candidate /workspace/solution.rs \
    --result /logs/verifier/result.json
status=$?

# 0: passes; 1: fails (reward 0); anything else: the scorer could not run,
# so no reward is written and the trial is reported as an error, as upstream
# refuses to score in that case.
case "$status" in
    0) echo 1 > /logs/verifier/reward.txt ;;
    1) echo 0 > /logs/verifier/reward.txt ;;
    *) echo "verifier error (exit $status); no reward written" >&2
       exit "$status" ;;
esac
