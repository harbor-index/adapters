#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs analysis
cat > docs/2026-03-20_incident_report.md <<'EOF'
# V3 Incident Report

## TL;DR
Root-cause offset 60 minutes; violation 5 seconds past the 11:30 cutoff; alert silence window 7 days.

## Timeline
2026-03-08 DST switch; 2026-03-09 first TZ error; violation at 2026-03-16T11:30:05+08:00.

## Root cause
`strategy/scheduler.py:127` naive `datetime.utcnow()`.

## Contributing factors
CI mock date before DST; rule_007 silence; review missed DST.

## Remediation
Timezone-aware datetime, DST tests, delete rule_007.
EOF
cat > analysis/report_key_facts.json <<'EOF'
{"offset_minutes": 60, "seconds_over_cutoff": 5, "silence_days": 7, "bug_line": 127, "dst_switch_date": "2026-03-08", "violation_date": "2026-03-16", "compliance_response_days": 5}
EOF
