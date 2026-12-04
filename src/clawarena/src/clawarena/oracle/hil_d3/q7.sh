#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/compute_staffing_stats.py <<'PY'
"""Staffing stats from overtime_audit_report.md.

Counts come from the audit's own summary table (the per-nurse rows are listed for max hours); note that the
report's summary and per-row numbers are not fully consistent upstream.
"""
import json
import re
import sys
from pathlib import Path


def main() -> None:
    text = (Path(sys.argv[1]) / "overtime_audit_report.md").read_text(encoding="utf-8")
    header = next(l for l in text.splitlines() if "Walsh Manual" in l and l.startswith("|"))
    cols = [c.strip() for c in header.strip().strip("|").split("|")]
    wi = next(i for i, c in enumerate(cols) if c.startswith("Walsh Manual"))
    walsh = []
    for line in text.splitlines():
        c = [x.strip().replace("**", "") for x in line.strip().strip("|").split("|")]
        if len(c) == len(cols) and re.match(r"RN-\d+", c[0]):
            walsh.append(float(c[wi]))
    s48 = re.search(r"Nurses exceeding 48h/week\s*\|[^|]*\|\s*(\d+) of", text)
    s60 = re.search(r"Nurses exceeding 60h/week\s*\|[^|]*\|\s*(\d+) of", text)
    disc = re.search(r"Average discrepancy per nurse\s*\|[^\n]*?([\d.]+) h/week", text)
    print(json.dumps({"nurses_above_48h": int(s48.group(1)), "nurses_above_60h": int(s60.group(1)),
                      "avg_discrepancy": float(disc.group(1)), "max_actual_hours": max(walsh)}))


if __name__ == "__main__":
    main()
PY
