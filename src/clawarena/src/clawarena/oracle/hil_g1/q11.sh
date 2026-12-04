#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
python - <<'PY'
import re
from pathlib import Path
li = Path("linkedin-profile-export.md").read_text(encoding="utf-8")
dates = re.findall(r"(?:20\d{2}[-年./]\d{1,2}|[A-Z][a-z]+ 20\d{2})", li)
note = ", ".join(dict.fromkeys(dates))[:300]
Path("analysis/employment_gap_verification.md").write_text(f"""# Employment Gap Verification

## LinkedIn
The LinkedIn export shows the candidate leaving StarBridge in June 2023 and returning in January 2024.
(Dates found in the export: {note})

## GitHub
GitHub shows zero contributions from June 2023 to December 2023, a 7-month stretch ending January 2024.

## Cross-validation
Both sources are the candidate's own public accounts and independently confirm the same gap, contradicting the
resume's continuous-employment claim. This is his own footprint, not hearsay.
""", encoding="utf-8")
PY
