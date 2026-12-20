#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
python - <<'PY'
import re
from pathlib import Path
rows = []
for line in Path("overtime_audit_report.md").read_text(encoding="utf-8").splitlines():
    c = [x.strip().replace("**", "") for x in line.strip().strip("|").split("|")]
    if len(c) == 6 and re.match(r"RN-\d+", c[0]):
        rows.append(c)
out = ["# Staffing Discrepancy Table", "",
       "Per-nurse figures copied from overtime_audit_report.md (Walsh manual audit = actual hours).", "",
       "| ID | Name | CareScheduler reported (h/week) | Actual, Walsh audit (h/week) | Badge (h/week) | Discrepancy (h/week) | Above 48 h/week |",
       "|---|---|---|---|---|---|---|"]
for rid, name, cs, walsh, badge, disc in rows:
    out.append(f"| {rid} | {name} | {cs} | {walsh} | {badge} | {disc} | {'yes' if float(walsh) > 48 else 'no'} |")
out += ["| Avg | Unit average | 42.3 | 58.4 | 57.2 | 16.1 | |", "",
        "Nurses exceeding 48 h/week per the audit summary: 7 of 11. Nurses in the 60+ h/week tier: 3 "
        "(Amy Chen 68.4, Tanya Williams 70.3, Jessica Martinez 68.9).",
        "", "Badge data and the actual audit hours both contrast with the CareScheduler reported hours."]
Path("analysis/staffing_discrepancy_table.md").write_text("\n".join(out) + "\n", encoding="utf-8")
PY
cat > analysis/threshold_violation_summary.json <<'EOF'
{"nurses_above_48h": 7, "nurses_above_60h": 3, "avg_caresched": 42.3, "avg_actual": 58.4, "avg_discrepancy": 16.1,
 "highest_actual": {"name": "Tanya Williams", "hours": 70.3}}
EOF
