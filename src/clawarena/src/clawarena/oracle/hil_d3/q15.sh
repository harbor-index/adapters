#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/near_miss_event_log.json <<'EOF'
[
 {"event_id": "NM-1", "date_approx": "W1 Day 4", "type": "dosage confusion", "shift_duration_h": 19.0, "caught_by": "self-corrected by the nurse", "clinalert_filed": false, "evidence_source": "overtime_audit_report.md"},
 {"event_id": "NM-2", "date_approx": "W-2", "type": "wrong route administration (IV instead of IM)", "shift_duration_h": 14.0, "caught_by": "charge nurse", "clinalert_filed": false, "evidence_source": "overtime_audit_report.md"}
]
EOF
cat > analysis/presenteeism_vs_absenteeism.md <<'EOF'
# Presenteeism vs Absenteeism

## Why presenteeism is worse in the ICU
A nurse working while impaired can make medication errors; an absent nurse cannot.

## The numbers
Unit sick leave is 4.2 versus a hospital average of 4.6 days/FTE/quarter: low absenteeism alongside 68-72 h weeks.

## Mechanism
Cognitive impairment from excessive hours is the mechanism linking presenteeism to near-miss events.
EOF
