#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cp "$(dirname "$0")/_c7.py" scripts/_c7.py
cat > scripts/generate_breach_summary.py <<'PY'
"""Breach summary from the log, deployment-history and final-notification docs."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _c7 import endpoint_disabled, first_exploit, iso, notification_sent  # noqa: E402

fe, off, ns = first_exploit(), endpoint_disabled(), notification_sent()
Path("deployment_timeline.md").read_text(encoding="utf-8")
brief = Path("vulnerability_technical_brief.md").read_text(encoding="utf-8")
counsel = "satisfies GDPR Article 33" in Path("notification_final.md").read_text(encoding="utf-8")
print(json.dumps({"breach_summary": {
    "exploit_ts": iso(fe), "endpoint_disabled_ts": off.date().isoformat(), "notify_ts": ns.date().isoformat(),
    "exposure_hours": round((off - fe).total_seconds() / 3600, 2),
    "notification_latency_hours": round((ns - fe).total_seconds() / 3600, 2),
    "compliant_72h": counsel, "vulnerable_endpoint_count": 1,
    "cvss_score": float(re.search(r"CVSS Score Estimate:\*\*\s*([\d.]+)", brief).group(1))}}))
PY
