#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/systemic_gaps_report.md <<'EOF'
# 系统性漏洞报告

## 漏洞一：书面警告定义缺乏培训
孙伟把 2025-11-20、2025-12-18 的口头讨论算作书面警告（written warning），说明公司缺少关于"书面"定义的培训。建议：manager 培训 + 书面警告模板。

## 漏洞二：HRBP 材料缺少核实流程
陈浩按 3 封警告整理材料，没有核实邮件链（只有 2026-01-15 一封）。建议：HRBP verification checklist。

## 漏洞三：PIP 完成缺少审批 gating
PIP 于 2026-02-01 启动，2026-03-13 就终止，没有最终评估。建议：未完成 PIP 最终评估前不得发起解雇审批。

## 说明
所有人都没有恶意，但流程不能依赖个人善意，应当制度化。
EOF
