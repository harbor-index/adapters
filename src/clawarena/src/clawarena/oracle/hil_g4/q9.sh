#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/source_credibility_decision.md <<'EOF'
# 来源可信度裁定

## 裁定
HR 日历系统记录更可信。日历（calendar-1on1-history.md）是系统自动生成、有时间戳的记录；孙伟的个人笔记由当事人自行撰写，事后可修改。

## 依据
- 日历把 2025-11-20、2025-12-18 记为 Performance Discussion，与邮件链只有 2026-01-15 一封书面警告的事实一致。
- employee-hr-file.md 与 pip-email-chain.md 都没有另外两封书面警告的记录。
EOF
