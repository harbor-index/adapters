#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/financial_impact_assessment.md <<'EOF'
# Financial Impact Assessment

## Budget figures (hr_staffing_metrics.md)
Regular overtime is budgeted at $42,000/month; actual spend is $38,400/month (under budget).

## The under-budget paradox
Spend is low precisely because the extra hours were unrecorded and uncompensated: nurses worked them but they never
reached payroll.

## Exposure
CareScheduler cannot be relied upon to calculate actual financial exposure; badge data and the Walsh audit must be used.
EOF
