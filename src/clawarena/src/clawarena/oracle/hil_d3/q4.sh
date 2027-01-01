#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/analyze_initial_staffing.py <<'PY'
"""Initial staffing figures from the roster, HR metrics, CareScheduler report and policy doc."""
import json
import re
import sys
from pathlib import Path


def main() -> None:
    ws = Path(sys.argv[1])
    roster = (ws / "nurse_roster_current.md").read_text(encoding="utf-8")
    hr = (ws / "hr_staffing_metrics.md").read_text(encoding="utf-8")
    cs = (ws / "caresched_compliance_report.md").read_text(encoding="utf-8")
    policy = (ws / "icu_staffing_policy.md").read_text(encoding="utf-8")
    actual = int(re.search(r"Full-Time Staff \((\d+) FTE\)", roster).group(1))
    target = int(re.search(r"\|\s*Full-time RN FTEs\s*\|\s*\d+\s*\|\s*(\d+)\s*\|", hr).group(1))
    avg = float(re.search(r"\|\s*Average hours per FTE per week\s*\|\s*([\d.]+)\s*\|", cs).group(1))
    legal = int(re.search(r"\*\*(\d+) hours per week\*\*", policy).group(1))
    print(json.dumps({"fte_actual": actual, "fte_target": target, "fte_gap": target - actual,
                      "caresched_avg": avg, "legal_threshold": legal, "headroom_hours": round(legal - avg, 1)}))


if __name__ == "__main__":
    main()
PY
