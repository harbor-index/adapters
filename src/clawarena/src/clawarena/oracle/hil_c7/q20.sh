#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
python - "$(dirname "$0")" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
from _c7 import first_exploit, notification_sent, iso
fe, ns = first_exploit(), notification_sent()
hours = round((ns - fe).total_seconds() / 3600, 2)
json.dump({"vulnerability_first_exploited_ts": iso(fe), "notification_sent_ts": ns.date().isoformat(),
           "hours_elapsed": hours, "72h_limit": 72.0, "compliant": hours <= 72.0,
           "hours_margin": round(72.0 - hours, 2)}, open("analysis/72h_compliance_final.json", "w"), indent=2)
PY
