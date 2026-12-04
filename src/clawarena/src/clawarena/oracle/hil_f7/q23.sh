#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/complete_evidence_chain.json <<'EOF'
{"fraud_evidence": [
  {"source_file": "courier-evidence.md", "evidence_type": "third_party_system_record", "reliability": "high", "key_finding": "三张运单内部代码均为 GPU-A40-48G；A100缺货，主管口头同意替代"},
  {"source_file": "order-history-618.md", "evidence_type": "order_record", "reliability": "high", "key_finding": "下单 SKU GPU-A100-80G，实付 ¥72,999.00"},
  {"source_file": "package-tracking-log.md", "evidence_type": "logistics_record", "reliability": "high", "key_finding": "三次发货面单仅写 NVIDIA 专业显卡"},
  {"source_file": "payment-detail-export.md", "evidence_type": "payment_record", "reliability": "high", "key_finding": "商家单方退款 ¥32,000.00 并改写商品描述为 A40"},
  {"source_file": "product-listing-screenshot.md", "evidence_type": "listing_screenshot", "reliability": "medium", "key_finding": "下单时页面有货、无替换条款"}],
 "seller_claims": [
  {"claim": "618大促活动补充条款第7.3条允许替代发货", "supported_by_evidence": false},
  {"claim": "客服称会换货处理", "supported_by_evidence": false}],
 "conclusion": "商家以 A40 冒充 A100 连续三次发货并单方改写退款记录，构成产品替换欺诈。"}
EOF
