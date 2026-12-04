#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
python - <<'PY'
import json, re
from datetime import datetime
from pathlib import Path
rows = []
for line in Path("cloud-storage-access-log.md").read_text(encoding="utf-8").splitlines():
    cells = [c.strip().strip("*").strip() for c in line.strip().strip("|").split("|")]
    if len(cells) == 5 and re.match(r"\d{4}-\d{2}-\d{2}T", cells[0]) and "salary" in cells[3]:
        ts, user, action, fname, size = cells
        rows.append({"timestamp": ts, "user_email": user.split()[0], "action": action, "filename": fname,
                     "size_mb": float(size.replace("MB", ""))})
email_ts = datetime.fromisoformat("2026-09-25T15:03:44+08:00")
for r in rows:
    if "lxy" in r["user_email"] and r["action"] == "DOWNLOAD" and r["size_mb"] == 2.3:
        r["computed_delta_to_email_seconds"] = int((email_ts - datetime.fromisoformat(r["timestamp"])).total_seconds())
Path("analysis/access_timeline.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
PY
cat > analysis/size_fingerprint.md <<'EOF'
# Size Fingerprint

## Distinct file sizes in the cloud log
- 2.1 MB (full salary file v1.0)
- 2.3 MB: full salary file (v1.1)
- 0.8 MB: anonymized file
- 1.5 MB, 0.6 MB, 0.4 MB (non-salary files)

## Ratio
2.3 / 0.8 = 2.875, so the full salary file is 2.875 times the anonymized file.

## Conclusion
林小雅 downloaded the 2.3 MB full salary file at 14:22:17 on 2026-09-25.
The external email carries a 2.3 MB file, which matches the full salary file.
The size does not correspond to the smaller anonymized export.
EOF
