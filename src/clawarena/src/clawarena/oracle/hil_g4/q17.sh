#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/documentation_timeline.md <<'EOF'
# 文档时间线

## 入职与警告
- 2024-06-01：入职（employee-hr-file.md），完成。
- 2026-01-15：第一封正式书面警告（pip-email-chain.md），完成。

## PIP
- 2026-02-01：PIP 启动通知（pip-email-chain.md），完成。
- 2026-02-15：PIP Week 2 check-in（邮件和日历均有），完成。
- 2026-03-01：PIP Week 4 check-in（todo-pip-followups.md），未完成，缺失。

## 终止
- 2026-03-13：终止生效（employee-hr-file.md），完成。
- 整个流程没有正式的 PIP 最终评估文档。
EOF
