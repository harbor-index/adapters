#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/alert_silence_analysis.md <<'EOF'
# Alert Silence Analysis: rule_007

## Rule
- id: rule_007 (pattern `TZ_CONVERT.*`, action silence)
- created_at: 2025-12-15 by zhaolei, reason: V1 migration compatibility warnings
- expires: null (never expired; still active)

## Silence window
From the first production TZ error on 2026-03-09 to the violation on 2026-03-16: 7 days.
In that window rule_007 silenced 5 alerts (TZ_CONVERT warnings on 03-09, 03-10, 03-11, 03-13, 03-16).
EOF
