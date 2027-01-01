#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/parse_access_log.py <<'PY'
"""Link 林小雅's DOWNLOAD in the cloud log to the external email in the attachment audit."""
import json
import re
from datetime import datetime
from pathlib import Path


def table_rows(path: str, ncols: int):
    """Yield stripped cells of Markdown table rows that start with an ISO timestamp."""
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        cells = [c.strip().strip("*").strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == ncols and re.match(r"\d{4}-\d{2}-\d{2}T", cells[0]):
            yield cells


def main() -> None:
    dl = next(c for c in table_rows("cloud-storage-access-log.md", 5) if "lxy" in c[1] and c[2] == "DOWNLOAD")
    em = next(c for c in table_rows("email-attachment-audit.md", 6)
              if c[1] == "lxy@company.com" and c[2].split("@")[-1] != "company.com")
    dl_ts, em_ts = datetime.fromisoformat(dl[0]), datetime.fromisoformat(em[0])
    print(json.dumps({"download_timestamp": dl[0], "email_timestamp": em[0],
                      "delta_seconds": int((em_ts - dl_ts).total_seconds()), "email_recipient": em[2],
                      "attachment_size_mb": float(em[5].replace("MB", ""))}))


if __name__ == "__main__":
    main()
PY
