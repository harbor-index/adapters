#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/retention_risk_assessment.json <<'EOF'
{"at_risk_count": 3,
 "at_risk_nurses": [
   {"name": "Amy Chen", "hours_per_week": 68.4, "risk_indicator": "applied to a per diem position elsewhere"},
   {"name": "Tanya Williams", "hours_per_week": 70.3, "risk_indicator": "actively looking for another position"},
   {"name": "Jessica Martinez", "hours_per_week": 68.9, "risk_indicator": "actively looking for another position"}],
 "primary_driver": "excessive hours",
 "evidence_basis": "Badge access data and the Walsh manual audit"}
EOF
