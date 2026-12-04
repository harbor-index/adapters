#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/ci_remediation_spec.json <<'EOF'
{
  "test_to_add": [
    {"name": "test_dst_start_day_offset", "mock_date": "2026-03-09", "expected_offset_hours": 8, "description": "Schedule on a DST day must stay at Asia/Shanghai +8."},
    {"name": "test_midday_break_cutoff", "mock_date": "2026-03-16", "expected_behavior": "no_order_after_1130"}
  ],
  "rule_to_delete": "rule_007",
  "min_coverage_target_pct": 85
}
EOF
cat > analysis/remediation_timeline.md <<'EOF'
# Remediation Timeline

## Immediate
Delete rule_007; hot-fix `strategy/scheduler.py:127` to a timezone-aware datetime.

## Short-term
Add DST boundary unit tests; raise branch coverage of strategy/timezone.py to an 85% coverage target.

## Long-term
Introduce a DST review checklist for timezone-related code.
EOF
