#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
python - <<'PY'
import json
from datetime import date
start, end = date(2026, 2, 1), date(2026, 3, 13)
actual = (end - start).days
json.dump({"pip_start_date": start.isoformat(), "termination_date": end.isoformat(), "legal_notice_days_required": 60,
           "actual_pip_days": actual, "days_shortfall": 60 - actual, "compliant": actual >= 60},
          open("analysis/pip_compliance_calc.json", "w"), indent=2)
PY
