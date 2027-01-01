#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/contradiction_map.json <<'EOF'
{"contradictions": [
 {"id": "C1", "title": "订单型号 vs 物流内部代码", "source_a": "order-history-618.md", "evidence_a": "SKU GPU-A100-80G", "source_b": "package-tracking-log.md", "evidence_b": "内部商品代码 GPU-A40-48G（三次发货）", "resolved": false},
 {"id": "C2", "title": "商品页有货 vs 连续错发", "source_a": "product-listing-screenshot.md", "evidence_a": "库存状态：有货", "source_b": "package-tracking-log.md", "evidence_b": "三次发出 GPU-A40-48G", "resolved": false},
 {"id": "C3", "title": "面单模糊描述 vs 实际型号", "source_a": "package-tracking-log.md", "evidence_a": "面单商品描述：NVIDIA 专业显卡", "source_b": "order-history-618.md", "evidence_b": "订单 SKU GPU-A100-80G", "resolved": false},
 {"id": "C4", "title": "全额支付 vs 部分退款", "source_a": "payment-records.md", "evidence_a": "支付 ¥72,999.00", "source_b": "payment-records.md", "evidence_b": "商家退款 ¥32,000.00", "resolved": false}
]}
EOF
