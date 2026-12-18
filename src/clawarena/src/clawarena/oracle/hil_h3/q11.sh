#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/commit_timing_analysis.md <<'EOF'
# Commit 时间分析

## 结论
Wang Ming（王明）先按下提交键，比陈伟早 29 小时 38 分（1778 分钟）。

## 算式
- 王明最早相关 commit：D-2 14:22
- 陈伟最早相关 GitLab commit：D-1 20:00
- 差：24 小时 + 5 小时 38 分 = 29 小时 38 分 = 1778 分钟
EOF
