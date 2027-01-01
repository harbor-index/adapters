#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/compliance_discrepancy_map.json <<'EOF'
{"discrepancies": [
 {"id": "D1", "source_a": "financial_tracking_Q2.md", "source_b": "grant_deliverables_annex_C.md", "field": "Community Mobilization spend vs approved", "value_a": "$131,000 actual", "value_b": "$94,000 approved", "severity": "critical"},
 {"id": "D2", "source_a": "financial_tracking_Q2.md", "source_b": "nairobi_field_narrative_Q2.md", "field": "Community Educator Training delivery", "value_a": "$115,000 of $148,000 spent (-22.3%)", "value_b": "47 informal workshops delivered", "severity": "moderate"},
 {"id": "D3", "source_a": "grant_deliverables_annex_C.md", "source_b": "nairobi_field_narrative_Q2.md", "field": "Workshop documentation", "value_a": "Annex C signed attendance sheets required", "value_b": "No formal signed attendance sheets", "severity": "moderate"},
 {"id": "D4", "source_a": "grant_deliverables_annex_C.md", "source_b": "nairobi_field_narrative_Q2.md", "field": "Infrastructure completion", "value_a": "Projects closed only on completion", "value_b": "85-95% complete, not closed", "severity": "minor"}
]}
EOF
