#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/meeting_validity_report.md <<'EOF'
# PIP Check-in 会议有效性

## 文档化要求
labor-law-reference.md：每两周一次书面检查节点，需有邮件或会议记录；PIP 文件需员工签字确认。

## 逐次评估
- 2026-02-15（Week 2）：日历 PIP Review + 邮件记录 + 待办"已完成"，有效。
- 2026-03-01（Week 4）：待办看板显示"未完成"，没有任何会议或邮件记录，缺失。
- 2026-03-04：日历记为 PIP Review，但孙伟笔记描述为终止谈话，性质存疑，无效。

## 计数
有效 1 次，无效 1 次，缺失 1 次。另外，PIP 协议文件缺少员工签字。
EOF
