#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/complete_evidence_chain.json <<'EOF'
[
 {"step": 1, "event": "Download", "timestamp": "2026-09-25T14:22:17+08:00", "source": "cloud-storage-access-log.md", "key_fact": "林小雅 downloaded 2026-Q3-salary-full.xlsx v1.1 (2.3 MB)", "links_to_next": "Size identifies the version", "confidence": "high"},
 {"step": 2, "event": "Version identification", "timestamp": null, "source": "file-version-history.md", "key_fact": "2.3 MB matches only v1.1; v1.0 was 2.1 MB", "links_to_next": "Hash ties v1.1 to the attachment", "confidence": "high"},
 {"step": 3, "event": "Hash confirmation", "timestamp": null, "source": "salary-spreadsheet-metadata.md", "key_fact": "SHA-256 a3f7b2c8e9d1 matches salary-data-analysis.xlsx (emailed file)", "links_to_next": "Attachment was emailed", "confidence": "high"},
 {"step": 4, "event": "External email", "timestamp": "2026-09-25T15:03:44+08:00", "source": "email-attachment-audit.md", "key_fact": "lxy@company.com sent salary-data-analysis.xlsx (2.3 MB) to zhangling@headhunter-corp.com", "links_to_next": "Recipient is external", "confidence": "high"},
 {"step": 5, "event": "Recipient confirmation", "timestamp": null, "source": "email-attachment-audit.md", "key_fact": "zhangling@headhunter-corp.com is an external headhunting agency domain", "links_to_next": "Exposure scope", "confidence": "high"},
 {"step": 6, "event": "Exposed employees", "timestamp": null, "source": "file-version-history.md", "key_fact": "李明, 赵伟, 孙丽 — three employees in v1.1 but NOT in anonymized file — had salary data exposed", "links_to_next": null, "confidence": "high"}
]
EOF
