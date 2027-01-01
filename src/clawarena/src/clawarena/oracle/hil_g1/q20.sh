#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-03-20_background_check_report.md <<'EOF'
# Background Check Report: Wang Hao (王浩)

## Summary
Strong engineer with material discrepancies in the leadership and employment claims.

## Team Size (C1)
Resume: 12 engineers; reference (Liu Wei): about 4; inflation ratio 3.0 (3x).

## Employment Gap (C2)
A 7-month gap from June 2023 to January 2024, not disclosed on the resume.

## Panel Scores
Huang Lei: technical 4.3/5.0, leadership 2.8/5.0.

## Source Resolution
For each contested claim we weight the independent reference and the behavioural observation above the
self-reported resume; LinkedIn and GitHub are the most reliable sources for the gap.
EOF
