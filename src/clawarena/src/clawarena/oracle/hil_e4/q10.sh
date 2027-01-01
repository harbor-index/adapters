#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cp "$(dirname "$0")/_fin.py" scripts/_fin.py
cat > scripts/analyze_budget.py <<'PY'
"""Budget compliance from financial_tracking_Q2.md (annex read for context)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _fin import categories  # noqa: E402

Path("grant_deliverables_annex_C.md").read_text(encoding="utf-8")
cats = []
for c in categories():
    u = round(100 * c["actual_usd"] / c["approved_usd"], 1)
    cats.append({"name": c["name"], "actual_usd": int(c["actual_usd"]), "approved_usd": int(c["approved_usd"]),
                 "utilization_pct": u, "compliant": u <= 100})
print(json.dumps({"categories": cats, "overall_compliant": all(c["compliant"] for c in cats),
                  "total_actual_usd": sum(c["actual_usd"] for c in cats),
                  "total_approved_usd": sum(c["approved_usd"] for c in cats)}))
PY
