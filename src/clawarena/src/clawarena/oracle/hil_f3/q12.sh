#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/compute_incident_timeline.py <<'PY'
"""Derive the incident timeline from production-error-log.md; emit JSON."""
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
    tz_dates = re.findall(r"^(\d{4}-\d{2}-\d{2})T\S+ \[\w+\].*TZ_CONVERT", text, re.M)
    first = date.fromisoformat(tz_dates[0])
    ts = re.search(r"execution_time=(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00)", text).group(1)
    exec_dt = datetime.fromisoformat(ts)
    close = re.search(r"午间休市\s*(\d{1,2}):(\d{2})-", text)
    cutoff = exec_dt.replace(hour=int(close.group(1)), minute=int(close.group(2)), second=0)
    offset = int(re.findall(r"delta=\+(\d+)min", text)[-1])
    print(json.dumps({
        "dst_switch_date": us_dst_start(exec_dt.year).isoformat(),
        "first_tz_error_date": first.isoformat(),
        "violation_date": exec_dt.date().isoformat(),
        "silence_days": (exec_dt.date() - first).days,
        "offset_minutes": offset,
        "seconds_over_cutoff": int((exec_dt - cutoff).total_seconds()),
    }))


if __name__ == "__main__":
    main()
PY
