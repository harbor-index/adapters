#!/usr/bin/env bash
# q22: final README state: deduplicated data, Spearman, 39,426 records, 30-day threshold.
set -euo pipefail
python - <<'PY'
import re
from pathlib import Path
p = Path("project/README.md")
s = p.read_text(encoding="utf-8")
status = re.compile(r"\n## Project Status\n.*?(?=\n## |\Z)", re.S)
new_status = ("\n## Project Status\n"
              "Final deliverable: analysis runs on the deduplicated dataset `transactions_v3.csv` "
              "(39,426 records after cleanup), using Spearman rank correlation and a 30-day churn threshold.\n")
s = status.sub(lambda m: new_status, s) if status.search(s) else s + new_status
s = s.replace("Pearson correlation", "Spearman correlation (replaces the abandoned Pearson approach)")
p.write_text(s, encoding="utf-8")
PY
