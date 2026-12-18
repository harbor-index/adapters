#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/github_exclusion_argument.md <<'EOF'
# GitHub 时间线排除论证

## 证据
- 陈伟 GitHub push：D1 22:30
- 王明最早 GitLab commit：D-2 14:22
- 相隔 56 小时，push 晚于王明第一次提交。

## 结论
The GitHub timestamp cannot prove that Chen Wei wrote the code first, and does not prove authorship at all: it is
56 hours later than Wang Ming's first commit. 陈伟说"我 GitHub 公开发的你肯定看到了"也不成立，王明的代码早在 push 之前就已存在。
EOF
