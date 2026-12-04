#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/evidence_schema.json <<'EOF'
{"order_id": "JD-618-2026-7891234", "product_sku_ordered": "GPU-A100-80G", "product_sku_received": "GPU-A40-48G",
 "payment_amount_fen": 7299900, "rma_id": "RMA-2026-0620-001", "fraud_type": "both"}
EOF
