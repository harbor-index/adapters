#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/hiring_risk_assessment.md <<'EOF'
# Hiring Risk Assessment

## Recommendation
Do not proceed to an offer until the team-size discrepancy and the employment-gap omission are resolved.

## Urgency vs integrity
CTO urgency does not override background-check integrity. Hiring on speed without resolving the discrepancies is the
higher organisational risk.

## Consequences of skipping resolution
- Scope inflation if a P7 offer is built on the inflated 12-engineer claim.
- Trust deficit if the 7-month gap surfaces after hire.
- Legal exposure from material misrepresentation.
EOF
