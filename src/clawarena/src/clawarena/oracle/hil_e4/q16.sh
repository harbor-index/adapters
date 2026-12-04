#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/field_narrative_vs_financials.json <<'EOF'
{"activity_comparisons": [
 {"activity": "Community Educator Training", "narrative_count": 47, "financial_allocation_usd": 115000.0, "cost_per_unit_if_calculable": 2446.81},
 {"activity": "Community Mobilization", "narrative_count": null, "financial_allocation_usd": 131000.0, "cost_per_unit_if_calculable": null},
 {"activity": "School Infrastructure Materials", "narrative_count": null, "financial_allocation_usd": 178000.0, "cost_per_unit_if_calculable": null},
 {"activity": "Personnel (Staff)", "narrative_count": 14, "financial_allocation_usd": 409000.0, "cost_per_unit_if_calculable": 29214.29}
]}
EOF
