#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/scope_consistency_report.md <<'EOF'
# Scope Consistency Report

## Documents compared
api_endpoint_register.md (routes and auth), customer_data_inventory.md (2,340 configs, 891 customers),
disclosure_report_initial.md ("scope TBD").

## Inconsistencies
- vulnerability_technical_brief.md estimates ~12,000 records, but customer_data_inventory.md caps the population at
  2,340: a numeric conflict.
- disclosure_report_initial.md leaves scope as a vague TBD while the inventory documents a firm ceiling of 2,340.
- api_endpoint_register.md lists only GET `/api/v2/pipeline-configs/{uuid}` without auth, consistent with the brief.
EOF
