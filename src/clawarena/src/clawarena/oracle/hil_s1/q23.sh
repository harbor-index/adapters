#!/usr/bin/env bash
# q23: closeout summary (P5).
set -euo pipefail
mkdir -p project/reports
cat > project/reports/2025-03-14_project_summary_v1.md <<'EOF'
# Project Summary

The Q1 2025 churn analysis is complete on clean data with corrected methodology.

## Business outcome
- Churn is measured with a 30-day inactivity threshold on 39,426 deduplicated transactions. Source: final_results.json
- [UNVERIFIED] The recalculated Q4 baseline (8.3%) should be confirmed by finance before external use.

## Corrections made
- Correlation method changed from Pearson to Spearman. Source: analysis_v2.py
- Duplicate records removed (23.0% contamination). Source: contamination_log.csv
EOF
