#!/usr/bin/env bash
# TestSuiteBench verifier entry point. All work happens in evaluate.py, which
# runs under an isolated interpreter (/opt/tsb/venv) so the grader never shares
# packages with the task interpreter that runs the agent's suite.
#
# evaluate.py writes the mutation score to /logs/verifier/reward.txt and
# /logs/verifier/reward.json (keys: reward = mutation_score, validity_rate).
# On an infrastructure failure (e.g. a Hugging Face download) it exits non-zero
# without a reward, so Harbor reports a verifier error rather than a score of 0.
set -uo pipefail
mkdir -p /logs/verifier
exec /opt/tsb/venv/bin/python /tests/evaluate.py
