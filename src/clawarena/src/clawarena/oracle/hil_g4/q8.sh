#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/1on1_discrepancy_analysis.md <<'EOF'
# 1-on-1 记录差异分析

## 执行摘要
- HR 日历（calendar-1on1-history.md）与孙伟笔记（sunwei-1on1-notes.md）在三次会议性质上不一致。
- 2026-03-04 是最关键冲突：日历记为 PIP Review，孙伟笔记描述为终止谈话。

## 逐次对照
- 2025-11-20：日历为 1:1 Performance Discussion；孙伟笔记把它算作一次"警告"。
- 2025-12-18：日历同样为 Performance Discussion；孙伟笔记又算一次"警告"。
- 2026-03-04：日历为 PIP Review -- 张涛；孙伟笔记描述为终止谈话。

## 结论
计数争议来自两次口头 performance discussion 被当作书面警告；2026-03-04 的性质差异需要单独核实。
EOF
