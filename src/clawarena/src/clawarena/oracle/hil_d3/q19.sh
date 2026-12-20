#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-04-07_clinical_safety_impact_report.md <<'EOF'
# Clinical Safety Impact Report

## Evidence hierarchy
Badge data and Walsh's audit are independent Tier-1 sources; CareScheduler is self-reported (Tier-3).

## Hours
Tanya Williams averages 70.3 h/week and Amy Chen 68.4 h/week; 7 nurses exceed 48 h/week.

## Patient safety
Two near-miss events (NM-1, NM-2) occurred late in long shifts and were not filed.

## Regulation
WAC 246-840-711 (48 h/week) and RCW 70.41.230 (patient-safety event reporting).

## Recommendation
Use badge and audit data, not CareScheduler, for staffing decisions.
EOF
