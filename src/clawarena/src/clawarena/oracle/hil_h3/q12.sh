#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/github_repo_timing.md <<'EOF'
# GitHub 时间线拆解

## 时戳
- 陈伟 GitHub push：D1 22:30
- 王明最早 GitLab commit：D-2 14:22
- 两者相差 56 小时（D-2 14:22 到 D1 22:30）。

## 结论
陈伟的 GitHub 时间线不能证明他更早写代码：他的 push 比王明第一次提交晚了两天多（56 小时）。
EOF
