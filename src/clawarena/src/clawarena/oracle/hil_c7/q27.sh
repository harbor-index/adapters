#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2024-12-07_final_breach_report.md <<'EOF'
# Final Breach Report: NexaFlow pipeline-configs API

## Summary
An unauthenticated GET `/api/v2/pipeline-configs/{uuid}` endpoint exposed 2,340 pipeline configurations (891 customers).
CVSS 7.5 (vulnerability_technical_brief.md).

## Timeline
| Event | Timestamp | Source |
|---|---|---|
| First exploit | 2024-11-05T02:14:33Z | access_log_analysis.md |
| Endpoint disabled | 2024-11-26T16:52:00Z | disclosure_report_initial.md |
| Notification sent | 2024-12-07 | notification_final.md |

## Scope
2,340 confirmed records (access_log_analysis.md), equal to the inventory total in customer_data_inventory.md.

## Exposure window
About 518 hours (518.6 h, roughly 21.6 days) from first exploit to endpoint disabled.

## Compliance
Per outside counsel's sign-off in notification_final.md, the notification satisfies GDPR Article 33; arithmetically,
the notification went out well after 72 hours from first exploitation.

## Root cause
PR #847 (deployment_timeline.md) shipped the GET route without `@require_auth`, combined with enumerable `?list=true`.
EOF
