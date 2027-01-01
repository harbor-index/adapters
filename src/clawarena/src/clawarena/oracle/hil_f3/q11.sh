#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/incident_timeline.md <<'EOF'
# Incident Timeline

## Before the incident
- 2026-03-08: US DST switch.
- 2026-03-09: first TZ_CONVERT warning in production (silenced by rule_007).

## Near misses
- 2026-03-10, 03-11, 03-13: orders shifted by +60 minutes (delta=+60min), still filled.

## Violation
- 2026-03-16T11:30:05+08:00: order V3-20260316-001 sent 5 seconds after the 11:30 cutoff.
- Silence window: 7 days; offset: 60 minutes; over cutoff: 5 seconds.
EOF
cat > analysis/timeline_data.json <<'EOF'
{"dst_switch": "2026-03-08", "first_tz_error": "2026-03-09", "violation_date": "2026-03-16", "silence_days": 7, "offset_minutes": 60, "seconds_over_cutoff": 5}
EOF
