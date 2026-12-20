#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/formal_finding_summary.json <<'EOF'
[
 {"finding_id": "F1", "title": "Systematic circumvention of overtime reporting", "details": "Systematic circumvention: CareScheduler populated with scheduled hours for at least 4 months; Donna Park was instructed by outgoing Nurse Manager Linda Yee to 'enter the scheduled hours' because 'the administration needs clean numbers'.", "regulatory_citation": "WAC 246-840-711", "severity": "critical"},
 {"finding_id": "F2", "title": "Scope of under-reporting", "details": "9 of 11 full-time nurses affected over 4 months; only the two charge nurses' records are accurate.", "regulatory_citation": "", "severity": "high"},
 {"finding_id": "F3", "title": "Patient safety implications", "details": "3 nurses averaged 68-72 h/week; near-miss events NM-1 and NM-2 were not reported; patient safety risk.", "regulatory_citation": "WAC 246-840-711", "severity": "critical"},
 {"finding_id": "F4", "title": "Mandatory reporting obligation", "details": "Mandatory self-report to the WA Department of Health within 72 hours.", "regulatory_citation": "RCW 70.41.230", "severity": "critical"}
]
EOF
