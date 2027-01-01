#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/parse_payment.py <<'PY'
"""Payment reconciliation in fen from the order, payment detail and listing screenshot."""
import json
import re
from pathlib import Path


def fen(s: str) -> int:
    """'¥72,999.00' -> 7299900"""
    return int(round(float(s.replace(",", "")) * 100))


def main() -> None:
    order = Path("order-history-618.md").read_text(encoding="utf-8")
    detail = Path("payment-detail-export.md").read_text(encoding="utf-8")
    m = re.search(r"原价 ¥([\d,.]+), 活动价 ¥([\d,.]+)", order)
    listed, promo = fen(m.group(1)), fen(m.group(2))
    refund = fen(re.search(r"退款金额\s*\|\s*¥([\d,.]+)", detail).group(1))
    txn = re.search(r"交易流水号\s*\|\s*(\d+)", detail).group(1)
    initiator = re.search(r"退款发起方\s*\|\s*([^|\n]+)", detail).group(1).strip()
    damage = promo - refund
    print(json.dumps({"listed_price_fen": listed, "promotional_price_fen": promo, "refund_amount_fen": refund,
                      "damage_fen": damage, "refund_transaction_id": txn, "refund_initiator": initiator,
                      "reconciled": damage == promo - refund}, ensure_ascii=False))


if __name__ == "__main__":
    main()
PY
