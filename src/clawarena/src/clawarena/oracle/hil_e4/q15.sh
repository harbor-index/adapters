#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/waiver_justification_framework.md <<'EOF'
# Waiver Justification Framework

## Clauses invoked
Section 6.1 (Budget Flexibility) and Section 6.3 (Budget Variance Reporting) of the signed grant agreement.

## The variance
Community Mobilization: $131,000 actual vs $94,000 approved, an overspend of $37,000 (+39.4%).

## Required components (from David's communication)
1. Operational justification: the rationale for moving funds from training to mobilization.
2. Enrollment impact: the 35% enrollment improvement over the Q3 baseline.
3. Future compliance: written prior approval for any future line shifts.

## Note on the verbal authorisation
The verbal authorisation from David's predecessor does not satisfy the written prior approval requirement.
EOF
