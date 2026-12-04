#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/fix_specification.md <<'EOF'
# Fix Specification

## Bug location
`strategy/scheduler.py:127`: `schedule_time = datetime.utcnow() + timedelta(hours=8)`.

## Fix
Use a timezone-aware datetime: `datetime.now(tz=ZoneInfo('Asia/Shanghai'))` (pytz also acceptable).

## Tests and alerting
- New DST boundary tests mocking 2026-03-08, 2026-03-09 and 2026-03-10.
- Delete rule_007 (or give it an explicit expiry).
EOF
