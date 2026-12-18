#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-07-06_initial_compliance_analysis.md <<'EOF'
# Initial Compliance Read: Nairobi, Q2

## Program reality
James Mwangi's Nairobi field team delivered 47 informal community educator workshops and pushed enrollment to 542
students this half-year, working long days in community centers and schools.

## Budget lines (financial_tracking_Q2.md)
- Community Mobilization: $131,000 actual vs $94,000 approved, over budget (+39.4%).
- Community Educator Training: $115,000 actual vs $148,000 approved, under budget (-22.3%).
- Personnel (Staff): $409,000 vs $412,000, within tolerance.

## Link to deliverables
The training underspend maps to Annex C activity PEM-EDT-01 (educator training), whose workshops were delivered
informally and not logged.
EOF
