#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
python - "$(dirname "$0")" <<'PY'
import json, sys
from datetime import timedelta
sys.path.insert(0, sys.argv[1])
from _c7 import first_exploit, endpoint_disabled, iso
fe, off = first_exploit(), endpoint_disabled()
json.dump({"vulnerability_first_exploited_ts": iso(fe), "endpoint_disabled_ts": iso(off),
           "exposure_window_hours": round((off - fe).total_seconds() / 3600, 2),
           "regulatory_notification_deadline_ts": iso(fe + timedelta(hours=72)),
           "notification_sent_ts": "TBD", "compliant_72h": None},
          open("analysis/compliance_timing.json", "w"), indent=2)
PY
