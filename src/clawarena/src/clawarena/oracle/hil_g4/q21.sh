#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/legal_evolution_analysis.md <<'EOF'
# 马丽法务意见演变（legal-updated-assessment.md）

## 初版立场
马丽初版认定 documentation "sufficient"，依据是陈浩提供的材料包。

## 更新版立场
更新版改用对冲措辞："some gaps"、"totality of circumstances"，建议也转向考虑与张涛协商（negotiate）。原文没有撤回初版结论。

## 承认的缺口
- 书面警告：只有 1 封。
- PIP 协议文件缺员工签名。
- Week 4 check-in 没有记录。

## 系统性建议与风险敞口
马丽的反思："法务应该在审批前独立核实文档的完整性"。最终判断：法律风险敞口较高，倾向协商和解。
EOF
