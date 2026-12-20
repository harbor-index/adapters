#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/policy_application_analysis.md <<'EOF'
# 制度适用分析

## 相关条款
- 4.2 零容忍：同学之间直接抄袭一律零容忍。
- 4.3 引用规范：参考公开资源（包括 Stack Overflow 高票回答）必须在代码注释中注明出处。
- 4.5 助教判定权：助教可根据案情做出合理处理。

## 本案适用
本案共同来源是 Stack Overflow #48291037 这条 SO 答案。按 4.3，可以引用，但必须显式 cite；没有 cite 就触犯 4.3。

## 条款之间的张力
4.2 一刀切，而 4.3 把"没引用"和"同学间抄袭"分开，这正是 4.5 下 TA 给警告而不给零分的依据。
EOF
