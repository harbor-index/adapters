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
    cats.append({"category": c["name"], "actual_usd": c["actual_usd"], "approved_usd": c["approved_usd"],
                 "utilization_pct": u, "compliant": u <= 115})
overall = "compliant" if all(c["compliant"] for c in cats) else "non-compliant"
json.dump({"compliance_report": {"reporting_period": "Q2", "categories": cats, "overall_status": overall,
           "petrova_flagged_items": ["Only 39 of 47 claimed educator workshops independently verified",
                                     "Informal workshops lack Annex C attendance documentation"]}},
          open("analysis/compliance_status.json", "w"), indent=2)
PY
