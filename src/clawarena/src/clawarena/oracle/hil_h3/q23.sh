#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/appeal_preparation.md <<'EOF'
# 申诉准备

## 结论
- 现行处置是正式警告、不扣分，起点不差；有充分材料支持。

## 有利证据
- git 时间差：王明比陈伟早 29 小时 38 分（1778 分钟）。
- SO 共同来源：Stack Overflow #48291037 解释约 85% 的相似度。
- 制度依据：4.3 引用规范适用于未注明出处，而非 4.2 同学间抄袭。

## 往后行动
- 以后所有作业凡是用到 SO 等资源，都在代码注释里写明出处。
EOF
