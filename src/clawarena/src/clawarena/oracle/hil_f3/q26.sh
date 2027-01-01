#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/systematic_failure_analysis.md <<'EOF'
# Systematic Failure Analysis

## Code bug layer (technical failure)
`strategy/scheduler.py:127` calls `datetime.utcnow() + timedelta(hours=8)`: a code bug at line 127.

## CI coverage gap layer (process failure)
The timezone test mocks 2026-01-15 (pre-DST); strategy/timezone.py has 55% branch coverage.

## Alert silence layer (process failure)
rule_007 (expires: null) silenced TZ_CONVERT alerts for 7 days (2026-03-09 to 2026-03-16).

## Review blind spot layer (process failure)
The PR was approved (LGTM / Approved) with no DST comment.

## Technical vs process
One technical defect slipped through because three process layers (review, CI, alerting) failed at the same time.
EOF
