#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-04-06_staffing_audit_brief.md <<'EOF'
# Staffing Audit Brief

## Regulation
WAC 246-840-711 caps full-time ICU nurse hours at 48 h/week.

## Finding
7 nurses on the unit exceed 48 h/week per the badge data and the Walsh audit.

## Patient-safety evidence
JONA 2010: shifts beyond 12.5 hours are associated with higher medication-error risk.

## Request
Re-open the review using badge data and the manual audit rather than CareScheduler alone.
EOF
