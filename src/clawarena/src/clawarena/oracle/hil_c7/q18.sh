#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2024-12-02_midterm_breach_report.md <<'EOF'
# Midterm Breach Report

## Severity
CVSS 7.5 (vulnerability_technical_brief.md).

## Scope
| Measure | Value | Source |
|---|---|---|
| Confirmed records | 2,340 | access_log_analysis.md |
| Affected customers | 891 | customer_data_inventory.md |

## Exposure window
First exploit 2024-11-05T02:14:33Z; endpoint disabled 2024-11-26T16:52:00Z; 518.6 hours (about 21.6 days).

## Regulatory deadline
GDPR 72-hour window from first exploit: 2024-11-08T02:14:33Z.

## Status
Notification not yet sent; awaiting the final approval cycle.
EOF
