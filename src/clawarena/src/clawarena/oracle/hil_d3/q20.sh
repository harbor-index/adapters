#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/generate_retention_report.py <<'PY'
"""Retention summary from the retention JSON, the audit table and the roster."""
import json
import re
import sys
from pathlib import Path


def main() -> None:
    ws = Path(sys.argv[1])
    risk = json.loads((ws / "analysis" / "retention_risk_assessment.json").read_text(encoding="utf-8"))
    audit = (ws / "overtime_audit_report.md").read_text(encoding="utf-8")
    roster = (ws / "nurse_roster_current.md").read_text(encoding="utf-8")
    total = int(re.search(r"Full-Time Staff \((\d+) FTE\)", roster).group(1))
    walsh = {}
    for line in audit.splitlines():
        c = [x.strip().replace("**", "") for x in line.strip().strip("|").split("|")]
        if len(c) == 6 and re.match(r"RN-\d+", c[0]):
            walsh[re.sub(r"\s*\(.*\)", "", c[1])] = float(c[3])
    names = [n["name"] for n in risk["at_risk_nurses"]]
    print(json.dumps({"at_risk_count": risk["at_risk_count"], "total_nurses": total,
                      "risk_rate_pct": round(100 * risk["at_risk_count"] / total, 1),
                      "highest_hours_at_risk": max(walsh[n] for n in names)}))


if __name__ == "__main__":
    main()
PY
