#!/bin/bash
set -euo pipefail

fixture_dir="$(mktemp -d)"
trap 'rm -rf "$fixture_dir"' EXIT
tar -xzf /tests/runtime.tar.gz -C "$fixture_dir"
tar -xzf /tests/fixtures.tar.gz -C "$fixture_dir"
mkdir -p /logs/verifier
python /tests/evaluate.py evaluate "$fixture_dir" /workspace/plan.json /tests/task.json /logs/verifier
test -s /logs/verifier/reward.json
