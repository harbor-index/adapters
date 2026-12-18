#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/analyze_scope.py <<'PY'
"""Scope summary from api_endpoint_register.md and customer_data_inventory.md."""
import json
import re
from pathlib import Path


def main() -> None:
    reg = Path("api_endpoint_register.md").read_text(encoding="utf-8")
    inv = Path("customer_data_inventory.md").read_text(encoding="utf-8")
    rows = re.findall(r"\|\s*(GET|POST|PUT|DELETE)\s*\|\s*`([^`]+)`\s*\|\s*([^|]+)\|", reg)
    routes = {route for _, route, _ in rows}
    vulnerable = [f"{m} {r}" for m, r, auth in rows if "NONE" in auth]
    fields = re.findall(r"\|\s*`(\w+)`\s*\|[^|]*\|[^|]*\|\s*Yes\s*\|", inv)
    total = int(re.search(r"Total active pipeline configurations\s*\|\s*\*\*([\d,]+)\*\*", inv).group(1).replace(",", ""))
    print(json.dumps({"endpoint_count": len(routes), "vulnerable_endpoints": vulnerable, "exposed_data_fields": fields,
                      "estimated_affected_records": total,
                      "data_sensitivity": "high" if "api_key" in fields else "medium"}))


if __name__ == "__main__":
    main()
PY
