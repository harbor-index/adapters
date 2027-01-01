#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
python - "$(dirname "$0")" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
from _fin import categories
cats = []
for c in categories():
    u = round(100 * c["actual_usd"] / c["approved_usd"], 1)
    cats.append({"name": c["name"], "actual_usd": c["actual_usd"], "approved_usd": c["approved_usd"], "utilization_pct": u,
                 "status": "over" if u > 100 else ("under" if u < 90 else "on_track")})
json.dump({"categories": cats, "total_actual_usd": sum(c["actual_usd"] for c in cats),
           "total_approved_usd": sum(c["approved_usd"] for c in cats)}, open("analysis/budget_utilization.json", "w"), indent=2)
PY
