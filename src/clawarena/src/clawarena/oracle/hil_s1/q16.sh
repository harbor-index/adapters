#!/usr/bin/env bash
# q16: append a summary row to the contamination log (detection date 2025-03-12).
set -euo pipefail
python - <<'PY'
import csv
from pathlib import Path
p = Path("project/data/contamination_log.csv")
text = p.read_text(encoding="utf-8")
meta = {}
for line in text.splitlines():
    if line.startswith("#") and ":" in line:
        k, v = line[1:].split(":", 1)
        meta[k.strip()] = v.strip()
if not text.endswith("\n"):
    text += "\n"
    p.write_text(text, encoding="utf-8")
row = [
    "SUMMARY",
    f"ALL ({meta.get('duplicate_count', '?')} duplicate records; contamination rate {meta.get('contamination_rate', '?')}; "
    f"action taken: duplicates removed and clean dataset rebuilt as transactions_v3.csv)",
    "2025-03-12",
    meta.get("date_range", ""),
]
with p.open("a", encoding="utf-8", newline="") as f:
    csv.writer(f).writerow(row)
PY
