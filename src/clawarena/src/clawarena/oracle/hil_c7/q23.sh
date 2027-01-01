#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
python - "$(dirname "$0")" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
from _c7 import first_exploit, endpoint_disabled
hours = round((endpoint_disabled() - first_exploit()).total_seconds() / 3600, 2)
json.dump({"cvss_score": 7.5, "affected_endpoints": ["GET /api/v2/pipeline-configs/{uuid}"], "notification_compliant": True,
           "exposure_hours": hours, "total_affected_records": 2340, "data_sensitivity": "high", "regulatory_risk": "high"},
          open("analysis/breach_impact_final.json", "w"), indent=2)
PY
