#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/courier_investigation_analysis.md <<'EOF'
# 快递员旁证分析

## 运单与内部代码
- SF-2026-0619-88761 → GPU-A40-48G
- SF-2026-0622-88922 → GPU-A40-48G
- SF-2026-0625-89103 → GPU-A40-48G

## 仓库备注（原文）
"A100缺货，主管口头同意发A40替代"：A100缺货坐实 618 期间库存为 0，与商品页"在售/有货"相反；"主管口头"是口头授权，不是书面授权。

## 支撑的矛盾
证据采集时间 2026-06-29。它同时支撑"订单系统 vs 物流系统"和"页面虚假在库"两类矛盾。
EOF
