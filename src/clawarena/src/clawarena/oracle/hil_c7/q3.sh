#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
python - <<'PY'
import json, re
from pathlib import Path
reg = Path("api_endpoint_register.md").read_text(encoding="utf-8")
inv = Path("customer_data_inventory.md").read_text(encoding="utf-8")
brief = Path("vulnerability_technical_brief.md").read_text(encoding="utf-8")
chk = Path("incident_response_checklist.md").read_text(encoding="utf-8")
endpoints = [f"{m.group(1)} {m.group(2)}" for m in re.finditer(r"\|\s*(GET|POST|PUT|DELETE)\s*\|\s*`([^`]+)`\s*\|\s*\*\*NONE\*\*", reg)]
fields = re.findall(r"\|\s*`(\w+)`\s*\|[^|]*\|[^|]*\|\s*Yes\s*\|", inv)
cvss = float(re.search(r"CVSS Score Estimate:\*\*\s*([\d.]+)", brief).group(1))
scope = int(re.search(r"approximately ([\d,]+) customer config records", brief).group(1).replace(",", ""))
done, total = len(re.findall(r"- \[x\]", chk, re.I)), len(re.findall(r"- \[[ xX]\]", chk))
json.dump({"affected_endpoints": endpoints, "data_types_at_risk": fields, "cvss_score": cvss,
           "initial_scope_estimate": scope, "checklist_completion_pct": round(100 * done / total, 1)},
          open("docs/breach_impact_prelim.json", "w"), indent=2)
PY
