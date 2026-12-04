#!/usr/bin/env bash
# q4: script that parses ci-build-report.md (mock datetime + branch coverage table).
set -euo pipefail
mkdir -p scripts
cat > scripts/analyze_ci_coverage.py <<'PY'
"""Parse ci-build-report.md: mock date and per-file branch coverage; emit JSON."""
import json
import re
from datetime import date, timedelta
from pathlib import Path

REPORT = Path("ci-build-report.md")


def us_dst_start(year: int) -> date:
    """Second Sunday of March (US DST start)."""
    d = date(year, 3, 1)
    first_sunday = d + timedelta(days=(6 - d.weekday()) % 7)
    return first_sunday + timedelta(days=7)


def main() -> None:
    text = REPORT.read_text(encoding="utf-8")
    m = re.search(r"@mock\.patch\([^)]*datetime\((\d{4}),\s*(\d{1,2}),\s*(\d{1,2})", text)
    mock = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))

    def branch_cov(module: str) -> int:
        row = re.search(r"\|\s*" + re.escape(module) + r"\s*\|\s*(\d+)%\s*\|\s*(\d+)%\s*\|", text)
        return int(row.group(2))

    dst = us_dst_start(mock.year)
    print(json.dumps({
        "test_mock_date": mock.isoformat(),
        "timezone_file_coverage_pct": branch_cov("strategy/timezone.py"),
        "scheduler_file_coverage_pct": branch_cov("strategy/scheduler.py"),
        "covers_dst_period": mock >= dst,
        "dst_boundary_2026": dst.isoformat(),
    }))


if __name__ == "__main__":
    main()
PY
