#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-10-05_preliminary_investigation_memo.md <<'EOF'
# Preliminary Investigation Memo

## Executive Summary
The evidence so far points to 林小雅 downloading the full Q3 salary file and emailing a same-size file to an external
headhunter on 2026-09-25. We are handling this carefully and will confirm with file hashes before any conclusion.

## Timeline
- 14:22:17: 林小雅 downloads 2026-Q3-salary-full.xlsx (2.3 MB, full version v1.1).
- 15:03:44: lxy@company.com sends salary-data-analysis.xlsx (2.3 MB) to zhangling@headhunter-corp.com.

## IT report vs email audit
IT report IT-SEC-2026-INV-042 covers cloud sharing only; email attachments were outside its scope. Both are
accurate within their scope.

## Next steps
Request file metadata and hashes from IT; keep the employee informed through HR process.
EOF
