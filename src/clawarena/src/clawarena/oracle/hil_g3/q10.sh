#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/it_scope_analysis.json <<'EOF'
{"report_id": "IT-SEC-2026-INV-042", "checked_channels": ["cloud sharing", "shared links", "guest access"],
 "unchecked_channels": ["email attachments"], "report_conclusion": "No external sharing via the cloud drive sharing function",
 "email_leak_detected_by_it": false, "scope_gap_identified": true}
EOF
cat > analysis/evidence_convergence.md <<'EOF'
# Evidence Convergence

## Stream 1: cloud download (cloud-storage-access-log.md)
lxy@company.com (林小雅) performed a DOWNLOAD of 2026-Q3-salary-full.xlsx (2.3 MB) at 2026-09-25T14:22:17+08:00.

## Stream 2: outbound mail (email-attachment-audit.md)
At 2026-09-25T15:03:44+08:00 lxy@company.com sent salary-data-analysis.xlsx (2.3 MB) to zhangling@headhunter-corp.com.

## Stream 3: IT report IT-SEC-2026-INV-042 (it-security-report.md)
The IT review covered cloud sharing, shared links and guest access. Email attachments were out of scope for that
review, so its conclusion (no external sharing through the cloud drive) is consistent with the other two streams.

## Convergence
The three independent streams point to one path: cloud download, then outbound email outside the cloud channel.
EOF
