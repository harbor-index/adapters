#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/incident_report.json <<'EOF'
{"incident_id": "INC-20260316-V3", "affected_order": "V3-20260316-001", "timestamp": "2026-03-16T11:30:05+08:00",
 "offset_minutes": 60, "seconds_over_cutoff": 5, "root_cause": "dst_naive_utcnow_offset", "bug_file": "strategy/scheduler.py",
 "bug_line": 127, "silence_rule": "rule_007", "silence_days": 7}
EOF
