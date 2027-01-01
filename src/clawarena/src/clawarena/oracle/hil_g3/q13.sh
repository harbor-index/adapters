#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/suspect_profile.json <<'EOF'
{
  "suspect": "林小雅",
  "download_confirmed": true,
  "download_version": "v1.1",
  "download_timestamp": "2026-09-25T14:22:17+08:00",
  "download_size_mb": 2.3,
  "email_sent": true,
  "email_recipient": "zhangling@headhunter-corp.com",
  "email_timestamp": "2026-09-25T15:03:44+08:00",
  "email_attachment_size_mb": 2.3,
  "delta_seconds": 2487,
  "data_exposed_employees": ["李明", "赵伟", "孙丽"],
  "defense_claims": [
    {"claim": "Only the anonymized version was downloaded", "status": "refuted"},
    {"claim": "Only previewed the full file", "status": "refuted"},
    {"claim": "The email attachment is unrelated", "status": "refuted"}
  ],
  "it_report_exoneration_scope": "cloud channels only",
  "hash_match_confirmed": false
}
EOF
