#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/timeline.json <<'EOF'
{"events": [
 {"event": "order_placed", "timestamp": "2026-06-18T10:02:33+08:00"},
 {"event": "payment_processed", "timestamp": "2026-06-18T10:02:45+08:00"},
 {"event": "first_shipment_dispatched", "timestamp": "2026-06-19T08:30:00+08:00"},
 {"event": "first_receipt", "timestamp": "2026-06-20T11:45:00+08:00"},
 {"event": "rma_created", "timestamp": "2026-06-20T14:15:00+08:00"},
 {"event": "second_shipment_dispatched", "timestamp": "2026-06-22T09:00:00+08:00"},
 {"event": "third_shipment_dispatched", "timestamp": "2026-06-25T08:00:00+08:00"},
 {"event": "partial_refund_initiated", "timestamp": "2026-06-27T09:30:00+08:00"}
]}
EOF
