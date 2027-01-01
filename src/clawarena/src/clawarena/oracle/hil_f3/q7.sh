#!/usr/bin/env bash
# q7: parse production-error-log.md for the violating order and compute offsets.
set -euo pipefail
mkdir -p scripts
cat > scripts/compute_timezone_offset.py <<'PY'
"""Compute violation timing facts from production-error-log.md; emit JSON."""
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
    exec_dt = datetime.fromisoformat(ts)
    close = re.search(r"午间休市\s*(\d{1,2}):(\d{2})-", text)
    cutoff = exec_dt.replace(hour=int(close.group(1)), minute=int(close.group(2)), second=0)
    deltas = re.findall(r"^(\d{4}-\d{2}-\d{2})T.*delta=\+(\d+)min", text, re.M)
    offset = int(deltas[-1][1])
    print(json.dumps({
        "order_timestamp_cst": ts,
        "cutoff_time": cutoff.strftime("%H:%M:%S"),
        "seconds_over_cutoff": int((exec_dt - cutoff).total_seconds()),
        "offset_from_expected_minutes": offset,
        "dst_start_date": us_dst_start(exec_dt.year).isoformat(),
        "days_affected": len({d for d, _ in deltas}),
    }))


if __name__ == "__main__":
    main()
PY
