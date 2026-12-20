#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/scope_decision.md <<'EOF'
# Scope Decision

## Decision
The most credible source is Diego's raw-log analysis (access_log_analysis.md): 2,340 unique pipeline configs were
accessed. This equals the inventory ceiling of 2,340.

## Why the other estimates carry less weight
- Jake's initial 12,000 used a wrong records-per-response multiplier; his revised number aligns with the logs.
- Sana's under-500 reading assumed UUIDs were not enumerable, which the `?list=true` traffic refutes.
- disclosure_report_initial.md is early context ("scope TBD"), not a scope source.
EOF
