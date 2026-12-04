#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/compute_compliance_metrics.py <<'PY'
"""Compliance metrics from the audit, badge analysis and formal findings."""
import json
import re
import sys
from pathlib import Path


def main() -> None:
    ws = Path(sys.argv[1])
    audit = (ws / "overtime_audit_report.md").read_text(encoding="utf-8")
    (ws / "badge_access_analysis.md").read_text(encoding="utf-8")
    findings = (ws / "caresched_audit_findings.md").read_text(encoding="utf-8")
    print(json.dumps({
        "finding_count": len(set(re.findall(r"### Finding (F\d)", findings))),
        "nurses_affected": int(re.search(r"affected \*\*(\d+) of \d+", findings).group(1)),
        "months_of_falsification": int(re.search(r"at least \*\*(\d+) months", findings).group(1)),
        "mandatory_reporting_hours": int(re.search(r"within \*\*(\d+) hours\*\*", findings).group(1)),
        "violations_above_48h": int(re.search(r"Nurses exceeding 48h/week\s*\|[^|]*\|\s*(\d+) of", audit).group(1)),
        "violations_above_60h": int(re.search(r"Nurses exceeding 60h/week\s*\|[^|]*\|\s*(\d+) of", audit).group(1)),
    }))


if __name__ == "__main__":
    main()
PY
