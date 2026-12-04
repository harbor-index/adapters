#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/deployment_vs_financial.md <<'EOF'
# Deployment vs Financial Records

## Staffing
The HR roster and the M&E deployment record agree: 14 staff (8 program officers, 4 community liaisons, 2 admin).

## Labour cost
Personnel actual labour cost: $409,000. Implied cost per staff member for the Q2 half-year: $409,000 / 14 = $29,214.29.

## Plausibility and caveat
Sophie's record: 47 workshops / 8 officers / 6 months = 0.98 workshops per officer per month, a plausible workload.
But deployment consistency does not substitute for Annex C documentation and does not prove that any specific
workshop occurred.
EOF
