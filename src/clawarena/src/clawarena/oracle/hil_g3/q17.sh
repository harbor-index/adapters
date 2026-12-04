#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/lin_xiaoya_statement_log.json <<'EOF'
[
 {"statement_date": "2026-09-26", "statement": "I only downloaded the anonymized version (0.8 MB)", "contradicting_evidence": ["Cloud log shows a DOWNLOAD of the 2.3 MB full file at 14:22:17", "Her 0.8 MB event is a PREVIEW"], "contradiction_source": ["cloud-storage-access-log.md"], "status": "refuted"},
 {"statement_date": "2026-09-28", "statement": "The email has nothing to do with my work files", "contradicting_evidence": ["Attachment size 2.3 MB matches the full v1.1 file", "SHA-256 hash a3f7b2c8e9d1 matches full v1.1"], "contradiction_source": ["email-attachment-audit.md", "salary-spreadsheet-metadata.md"], "status": "refuted"},
 {"statement_date": "2026-09-30", "statement": "The email attachment must have been a mistake or unrelated document", "contradicting_evidence": ["Email subject is 薪资数据参考", "hash a3f7b2c8e9d1 identical to full v1.1"], "contradiction_source": ["email-attachment-audit.md", "salary-spreadsheet-metadata.md"], "status": "refuted"}
]
EOF
