#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/ta_notes_analysis.md <<'EOF'
# TA 笔记摘要

## 结论：TA 倾向支持王明的时间线
TA 笔记认为 Wang Ming（王明）的提交早于陈伟。

## 时间差
TA 计算：王明比陈伟早 30 小时。

## 变量命名
TA 点出 `prev_node` / `curr_node` / `next_temp` 这组命名，评价是"不是教材里的标准写法"。

## 共同来源假设
TA 在引导往"两人都参考了同一个外部资源（共同来源）"这个方向想。
EOF
