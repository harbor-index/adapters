#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/cross_reference_report.md <<'EOF'
# Cross-Reference Report

## Documents
financial_tracking_Q2.md, pemberton_dashboard_Q2.md and pemberton_grant_agreement_excerpt.md.

## Budget envelope
The approved Year 2 envelope is $933,000 in the financial tracking table; the dashboard reports the same $933,000,
so Rachel's 8% difference is not borne out. Community Mobilization's $94,000 approved line is consistent too.

## Deliverable categories
All three use the same Annex C activity categories (PEM-EDT, PEM-INF, PEM-GOV); the grant agreement's Section 6.1
per-line rule governs the +39.4% Community Mobilization variance.
EOF
