#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/incident_postmortem.json <<'EOF'
{"incident_id": "INC-20260316-V3", "severity": "P1", "duration_days": 8, "offset_minutes": 60, "seconds_over_cutoff": 5,
 "root_cause_file": "strategy/scheduler.py", "root_cause_line": 127,
 "contributing_factors": ["ci_dst_coverage_gap", "alert_silence_rule_007", "review_missed_dst"],
 "immediate_actions": ["delete rule_007", "hot-fix scheduler.py:127"], "long_term_actions": ["DST review checklist"]}
EOF
