#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-03-17_compliance_response.md <<'EOF'
# Compliance Response: V3 trading-hours violation

## Violation
Order V3-20260316-001 executed at 2026-03-16T11:30:05+08:00, 5 sec after the 11:30:00 cutoff (midday break).

## Root cause
`strategy/scheduler.py:127` uses `datetime.utcnow() + timedelta(hours=8)`; after DST began the schedule shifted
by +60 min (60 minutes).

## CI vs production
CI passed all tests because its timezone test mocks 2026-01-15 (no DST); production ran on DST dates and shifted
by 60 minutes. CI coverage of DST was therefore insufficient.

## Remediation
Timezone-aware scheduling (ZoneInfo Asia/Shanghai), DST boundary tests, and removal of alert rule_007.
EOF
