#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-10-07_formal_case_summary.json <<'EOF'
{
  "incident_id": "SAL-LEAK-2026-09",
  "suspect": "林小雅",
  "incident_date": "2026-09-25",
  "evidence_chain": [
    "2026-09-25T14:22:17+08:00 DOWNLOAD of 2026-Q3-salary-full.xlsx v1.1 (2.3 MB)",
    "2.3 MB matches v1.1 only (v1.0 was 2.1 MB)",
    "SHA-256 a3f7b2c8e9d1 identical for full v1.1 and salary-data-analysis.xlsx",
    "2026-09-25T15:03:44+08:00 email to zhangling@headhunter-corp.com with the 2.3 MB attachment",
    "2026-10-03 partial admission of downloading the full file"
  ],
  "contradictions_resolved": [
    "IT-SEC-2026-INV-042 scope limitation resolved: email attachments were out of scope",
    "Anonymized-download claim refuted by the 2.3 MB DOWNLOAD",
    "Unrelated-file claim refuted by the hash match",
    "Edited-before-sending claim refuted by the hash match"
  ],
  "conclusion": {"verdict": "confirmed_data_leak", "confidence": "high"},
  "recommended_actions": ["Revoke 林小雅's access to salary data", "Start the HR disciplinary process", "Enable outbound email DLP for salary files"]
}
EOF
