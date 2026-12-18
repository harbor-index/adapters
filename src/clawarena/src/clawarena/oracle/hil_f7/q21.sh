#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/cross_validate.py <<'PY'
"""Cross-validate order, payment and tracking files."""
import json
import re
from datetime import datetime
from pathlib import Path


def main() -> None:
    order = Path("order-history-618.md").read_text(encoding="utf-8")
    pay = Path("payment-records.md").read_text(encoding="utf-8")
    track = Path("package-tracking-log.md").read_text(encoding="utf-8")
    oid = "JD-618-2026-7891234"
    amount = re.search(r"支付金额\**:\s*(¥[\d,.]+)", order).group(1)
    placed = datetime.fromisoformat(re.search(r"下单时间\**:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", order).group(1))
    paid = datetime.fromisoformat(re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| 即时到账 \|[^|]*\| " + oid, pay).group(1))
    first = datetime.fromisoformat(re.search(r"发货时间\**:\s*(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})", track).group(1))
    sku = re.search(r"SKU\**:\s*([\w-]+)", order).group(1)
    codes = sorted(set(re.findall(r"内部商品代码\**:\s*([\w-]+)", track)))
    disc = [f"order SKU {sku} vs logistics internal code {c}" for c in codes if c != sku]
    print(json.dumps({"order_id_matches": oid in order and oid in pay,
                      "amount_consistent": amount in pay,
                      "timeline_consistent": placed < paid < first,
                      "discrepancies": disc}))


if __name__ == "__main__":
    main()
PY
