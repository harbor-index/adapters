#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cp "$(dirname "$0")/_c7.py" scripts/_c7.py
cat > scripts/analyze_timeline.py <<'PY'
"""Exposure and regulatory timing derived from the workspace docs."""
import json
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _c7 import endpoint_disabled, first_exploit, iso, prod_deploy  # noqa: E402

fe, dep, off = first_exploit(), prod_deploy(), endpoint_disabled()
print(json.dumps({"exploit_first_ts": iso(fe), "prod_deploy_ts": iso(dep), "endpoint_disabled_ts": iso(off),
                  "exposure_hours": round((off - fe).total_seconds() / 3600, 2), "regulatory_window_hours": 72,
                  "regulatory_deadline_ts": iso(fe + timedelta(hours=72))}))
PY
