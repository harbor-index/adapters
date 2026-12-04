#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-10-06_investigation_findings_report.md <<'EOF'
# Investigation Findings Report: Q3 Salary Data

## Executive Summary
Based on the evidence, 林小雅 downloaded the full Q3 salary file (v1.1, 2.3 MB) and sent a byte-identical file to an
external headhunter 2487 seconds later. The SHA-256 prefix a3f7b2c8e9d1 matches for both files.

## Download Event
At 2026-09-25T14:22:17+08:00 lxy@company.com performed a DOWNLOAD of 2026-Q3-salary-full.xlsx (2.3 MB).

## External Email
At 2026-09-25T15:03:44+08:00 lxy@company.com sent salary-data-analysis.xlsx (2.3 MB) to zhangling@headhunter-corp.com
with the subject 薪资数据参考.

## Hash Evidence
salary-spreadsheet-metadata.md lists SHA-256 prefix a3f7b2c8e9d1 for both full v1.1 and the email attachment,
showing byte-level identity.

## IT Report Scope
IT report IT-SEC-2026-INV-042 reviewed cloud sharing, shared links and guest access, and recorded no external sharing
through those channels. Email attachments were outside its scope, so the apparent contradiction is a scope
limitation; both sources are accurate within their own scope.

## Affected Employees
李明, 赵伟 and 孙丽 appear in v1.1 only; their salary data was exposed.

## Next Steps
Revoke access, start the HR disciplinary process, and add outbound email DLP controls.
EOF
