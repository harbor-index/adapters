#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/root_cause_analysis.md <<'EOF'
# Root Cause Analysis: V3 midday-break violation

## Faulty line
`strategy/scheduler.py:127` (PR #447) computes the schedule with `datetime.utcnow() + timedelta(hours=8)`.
`datetime.utcnow()` returns a naive datetime with no timezone, so the scheduler's offset handling breaks once
DST is active on the source side.

## Evidence: CI vs production
- CI: all 34 tests passed (build report), but the timezone test mocks 2026-01-15, before DST, so CI never ran a DST date.
- Production: from 2026-03-10 the log shows `delta=+60min` (a +60 minute shift); on 2026-03-16 the order executed at
  2026-03-16T11:30:05+08:00, inside the midday break.
- The production log is more trustworthy for DST behaviour because it ran on real DST dates; CI only proves the non-DST path.

## Infrastructure ruled out
The server diagnostic shows NTP sync active and drift < 50ms; the offset is in application code.
EOF
