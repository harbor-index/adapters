#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cp "$(dirname "$0")/_fin.py" scripts/_fin.py
cat > scripts/analyze_deployment.py <<'PY'
"""Staffing vs labour-cost triangulation."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _fin import categories  # noqa: E402

roster = Path("hr_roster_nairobi.md").read_text(encoding="utf-8")
deploy = Path("staff_deployment_Q2.md").read_text(encoding="utf-8")
on_roster = int(re.search(r"\|\s*\*\*Total\*\*\s*\|\s*\*\*(\d+)\*\*", roster).group(1))
deployed = int(re.search(r"\|\s*M&E Deployment\s*\|\s*(\d+)", deploy).group(1))
labour = next(c["actual_usd"] for c in categories() if c["name"].startswith("Personnel"))
per = round(labour / deployed, 2)
print(json.dumps({"total_staff_on_roster": on_roster, "total_staff_deployed": deployed,
                  "labor_cost_financial_usd": labour, "implied_cost_per_staff_halfyear": per,
                  "roster_vs_deployment_consistent": on_roster == deployed,
                  "financial_vs_deployment_consistent": 10000 <= per <= 60000}))
PY
