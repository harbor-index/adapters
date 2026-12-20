#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/合同违约分析.md <<'EOF'
# 合同违约分析

## 合同条款
- 第 4.2 条：合作数据须为 verified data（API 导出或第三方监测）。
- 第 7.3 条：效果数据以平台官方后台为准，截图不算 verified data。
- 第 9.1 条：提供虚假数据时甲方有权要求更正并向品牌方澄清。

## 合同基线 vs 实际
官方互动率 3.7%（近 30 天 4.2%），MCN 报告 9.3%；官方播放 50,234，MCN 报告 120,000。合同基线和官方数据一致，夸大的是 MCN 报告。

## 判断
官方 API 数据更可信，MCN 自报数据违反合同。
EOF
