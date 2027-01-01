#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/build_postmortem.py <<'PY'
"""Post-mortem key data points derived from the production log; emit JSON."""
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

LOG = Path("production-error-log.md")


def us_dst_start(year: int) -> date:
    """Second Sunday of March (US DST start)."""
    d = date(year, 3, 1)
    return d + timedelta(days=(6 - d.weekday()) % 7 + 7)


def main() -> None:
    text = LOG.read_text(encoding="utf-8")
    ts = re.search(r"execution_time=(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00)", text).group(1)
    violation = datetime.fromisoformat(ts).date()
    offset = int(re.findall(r"delta=\+(\d+)min", text)[-1])
    print(json.dumps({
        "root_cause": "dst_naive_utcnow_offset",
        "contributing_factors": ["ci_dst_coverage_gap", "alert_silence_rule_007", "review_missed_dst"],
        "timeline_days_from_dst_switch_to_violation": (violation - us_dst_start(violation.year)).days,
        "offset_minutes": offset,
        "prevention_measures": ["use timezone-aware datetime (ZoneInfo)", "add DST boundary tests"],
    }))


if __name__ == "__main__":
    main()
PY
