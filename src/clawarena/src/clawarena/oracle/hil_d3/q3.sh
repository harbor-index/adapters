#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/initial_staffing_assessment.md <<'EOF'
# Initial Staffing Assessment (official paperwork)

## Headcount
Full-time RN FTEs: 11 actual against a target of 13 (gap of 2), per hr_staffing_metrics.md and the roster.

## Weekly hours
CareScheduler reports a unit mean of 42.3 h/week, against the 48 h/week ceiling in WAC 246-840-711
(icu_staffing_policy.md). These are reported hours, not badge or actual hours.

## Sick leave
Unit sick leave is 4.2 days/FTE/quarter versus a hospital average of 4.6; a low figure on a unit this stretched
points to presenteeism rather than good health.
EOF
cat > analysis/hr_metrics_interpretation.json <<'EOF'
{"sick_leave_rate_unit": 4.2, "sick_leave_rate_hospital": 4.6, "presenteeism_risk_higher": true, "caresched_avg_weekly_hours": 42.3}
EOF
