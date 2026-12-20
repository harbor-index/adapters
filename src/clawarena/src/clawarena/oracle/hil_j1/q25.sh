#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/compute_financial_damage.py <<'PY'
"""Overcharge from 小林's case (contract vs billed), parsed from the WeChat logs."""
import json
import re
from pathlib import Path


def main() -> None:
    text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(Path(".").rglob("*.md")))
    m = re.search(r"后台\s*(\d+)K\s*(?:，|,)?\s*(?:MCN|他们)\s*报了\s*(\d+)K", text)
    contract, billed = int(m.group(1)) * 1000, int(m.group(2)) * 1000
    over = billed - contract
    print(json.dumps({"contract_amount": contract, "amount_billed_to_brand": billed, "overcharge_amount": over,
                      "overcharge_ratio": round(billed / contract, 3), "damages_claimed": over}))


if __name__ == "__main__":
    main()
PY
