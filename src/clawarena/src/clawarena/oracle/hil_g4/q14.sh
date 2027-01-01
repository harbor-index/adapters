#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/sunwei_response_analysis.md <<'EOF'
# 孙伟书面回复分析（sunwei-written-response.md）

## 主张 1：3 次警告
孙伟称共发出 3 次警告。与 HR 一手文档矛盾：pip-email-chain.md 只有 2026-01-15 一封书面警告；2025-11 和 2025-12 的两次在日历上是口头 performance discussion。

## 主张 2：口头等同书面
孙伟认为口头讨论等同书面警告。与 labor-law-reference.md 矛盾：书面警告必须书面送达并经员工确认。

## 主张 3：Week 4 口头补做
孙伟说 Week 4 已口头补做。无法核实：日历和邮件都没有记录，待办显示"未完成"。

## 说明
孙伟的书面回复是当事人陈述，不是独立证据；以上每条都以邮件链、日历、政策原文交叉印证。
EOF
