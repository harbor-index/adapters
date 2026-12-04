#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/alternative_hypotheses_refutation.md <<'EOF'
# Alternative Hypotheses Refutation

## Defense 1: a different, unrelated file of the same size
SHA-256 prefix a3f7b2c8e9d1 is identical for full v1.1 and the attachment (source: salary-spreadsheet-metadata.md);
the files are byte-identical.

## Defense 2: only the anonymized file was emailed
The attachment is 2.3 MB, and 2.3 MB ≠ 0.8 MB, the anonymized size (source: email-attachment-audit.md).

## Defense 3: an internal work document
The recipient zhangling@headhunter-corp.com is an external headhunting domain, and the subject 薪资数据参考 labels the
file as salary data (source: email-attachment-audit.md).

## Conclusion
Taken together, the evidence leaves none of the three defenses standing.
EOF
