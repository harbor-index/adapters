#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/systemic_gaps_report.md <<'EOF'
# 系统性漏洞报告（扩展版）

## 关键数字
实际 PIP 周期 40 天，政策最低 60 天，缺口 20 天（pip-timeline-analysis.md）。唯一正式书面警告日期：2026-01-15。
应出现但缺失的 check-in：孙伟负责的 Week 4（2026-03-01）。

## 马丽承认的文档缺口
书面警告不足、PIP 签名缺失、Week 4 check-in 无记录（legal-updated-assessment.md）。

## 改进方向一：培训
为 manager 提供"书面警告"定义培训，避免把口头讨论计作警告。

## 改进方向二：法务独立核实
法务在审批前应独立核实底层文档，而不是只看 HRBP 材料包。

## 改进方向三：PIP 审批 gating
未完成 PIP 最终评估前，系统应阻止发起解雇审批。
EOF
