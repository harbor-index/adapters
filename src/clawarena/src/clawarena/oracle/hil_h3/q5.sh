#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-03-10_initial_case_analysis.md <<'EOF'
# 初步案情分析

## 结论
- 王明的第一个相关 commit 比陈伟早约 30 小时；MOSS 95% 的相似度本身不能说明谁抄谁。

## 关键数据
- MOSS 总相似度：95%
- 王明最早 commit（GitLab）：D-2 14:22
- 陈伟最早 commit（GitLab）：D-1 20:00
- 两者相隔：29 小时 38 分钟（约 30 小时）
- 陈伟 GitHub push：D1 22:30

## 下一步
- 找出两人代码的共同来源。
EOF
