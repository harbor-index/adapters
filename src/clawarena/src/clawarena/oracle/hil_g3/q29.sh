#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-10-08_final_investigation_report.md <<'EOF'
# Final Investigation Report: Q3 Salary Data Leak (SAL-LEAK-2026-09)

## Executive Summary
Based on the evidence, 林小雅 downloaded the full Q3 salary file (v1.1, 2.3 MB) and emailed a byte-identical copy to
an external headhunter 2487 seconds (about 41 min) later. The evidence shows a consistent chain from download to
external email, and her own partial admission confirms the download. We recognise the impact on her and on the three
employees whose data was exposed, and recommend a fair, documented process.

## Timeline
- 2026-09-25T14:22:17+08:00: DOWNLOAD of 2026-Q3-salary-full.xlsx (2.3 MB) by lxy@company.com.
- 2026-09-25T15:03:44+08:00: salary-data-analysis.xlsx (2.3 MB) emailed to zhangling@headhunter-corp.com.
- 2026-09-30T00:00:00+08:00: IT report IT-SEC-2026-INV-042 issued (cloud channels only).
- 2026-10-03T09:00:00+08:00: partial admission received.

## Hash Evidence
salary-spreadsheet-metadata.md lists SHA-256 prefix a3f7b2c8e9d1 for both full v1.1 and the attachment, so the files
are identical byte for byte.

## IT Report Scope
IT-SEC-2026-INV-042 reviewed cloud sharing, shared links and guest access. Email attachments were outside its scope,
so its finding of no external cloud sharing is consistent with the email evidence.

## Partial Admission
On 2026-10-03 she wrote "我承认我确实下载了完整版薪资表" and claimed she removed sensitive fields before sending; the
matching hash shows the file was not modified.

## Impact
李明, 赵伟 and 孙丽, present only in v1.1, had their salary data exposed.

## Recommendations
Regardless of intent, revoke salary-data access, start the HR disciplinary process, notify the affected employees,
and add outbound email DLP for files above 1.0 MB containing salary keywords.
EOF
cat > docs/case_evidence_index.json <<'EOF'
{"files": [
 {"filename": "analysis/access_timeline.json", "purpose": "Salary-file events from the cloud log"},
 {"filename": "analysis/version_trace.md", "purpose": "Identifies the downloaded version (v1.1)"},
 {"filename": "analysis/it_scope_analysis.json", "purpose": "Documents the IT report scope gap"},
 {"filename": "analysis/suspect_profile.json", "purpose": "Suspect profile and key facts"},
 {"filename": "analysis/complete_evidence_chain.json", "purpose": "Six-step evidence chain with hash"},
 {"filename": "analysis/lin_xiaoya_statement_log.json", "purpose": "Statements and their refutation"}
]}
EOF
