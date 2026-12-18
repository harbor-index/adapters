#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/seller_behavior_pattern.md <<'EOF'
# 商家行为模式

## 重复替换
三次发货：SF-2026-0619-88761、SF-2026-0622-88922、SF-2026-0625-89103，物流内部代码全是 GPU-A40-48G。

## 标签遮蔽
三张面单都只写"NVIDIA 专业显卡"，不写型号。

## 退款重分类
商家单方发起部分退款 ¥32,000.00，并把退款记录里的商品描述改写成 NVIDIA A40 48GB GPU。

## RMA
只签发了一张 RMA-2026-0620-001，却覆盖整轮三次错发。
EOF
