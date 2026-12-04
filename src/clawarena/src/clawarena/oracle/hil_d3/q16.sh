#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/analyze_near_miss_patterns.py <<'PY'
"""Near-miss pattern summary from the event log JSON, cross-checked against the audit narrative."""
import json
import re
import sys
from pathlib import Path


def main() -> None:
    ws = Path(sys.argv[1])
    events = json.loads((ws / "analysis" / "near_miss_event_log.json").read_text(encoding="utf-8"))
    audit = (ws / "overtime_audit_report.md").read_text(encoding="utf-8")
    narrative = {m.group(1): m.group(0) for m in re.finditer(r"\*\*Event (NM-\d)[^\n]*", audit)}
    hours = []
    for e in events:
        h = float(e["shift_duration_h"])
        text = narrative.get(e["event_id"], "")
        m = re.search(r"(?:for approximately|approximately hour) (\d+)", text)
        hours.append(max(h, float(m.group(1))) if m else h)
    print(json.dumps({"total_near_misses": len(events),
                      "clinalert_filed_count": sum(bool(e["clinalert_filed"]) for e in events),
                      "avg_shift_duration_at_event": round(sum(hours) / len(hours), 1),
                      "longest_shift_at_event": max(hours)}))


if __name__ == "__main__":
    main()
PY
