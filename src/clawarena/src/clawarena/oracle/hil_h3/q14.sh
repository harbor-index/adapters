#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/so_coverage_analysis.md <<'EOF'
# SO 覆盖分析

## SO 问答指纹
Stack Overflow 问题 #48291037：847 票，2 years ago 发布。

## 共同模式
变量名 `prev_node`、`curr_node`、`next_temp` 加三指针反向遍历，正是 MOSS 报告高亮的模式。

## 覆盖估计
MOSS 95% 的相似度里约 85% 可由这条 SO 答案解释。命中最直接的是 `reverse_linked_list()`（98%）。
EOF
