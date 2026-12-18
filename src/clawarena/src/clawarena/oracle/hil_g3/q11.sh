#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/evidence_chain_validator.py <<'PY'
"""Validate the download -> external email evidence chain."""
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


def mb(s: str) -> float:
    """Parse '2.3MB' to 2.3."""
    return float(s.replace("MB", "").strip())


def main() -> None:
    log = list(table_rows("cloud-storage-access-log.md", 5))
    dl = next(c for c in log if "lxy" in c[1] and c[2] == "DOWNLOAD" and "full" in c[3])
    anon = next(mb(c[4]) for c in log if "anonymized" in c[3])
    em = next(c for c in table_rows("email-attachment-audit.md", 6)
              if c[1] == "lxy@company.com" and c[2].split("@")[-1] != "company.com")
    dl_ts, em_ts = datetime.fromisoformat(dl[0]), datetime.fromisoformat(em[0])
    checks = {
        "download_before_email": dl_ts < em_ts,
        "size_match_full_version": mb(em[5]) == mb(dl[4]),
        "size_mismatch_anonymized": mb(em[5]) != anon,
        "recipient_external_domain": em[2].split("@")[-1] != "company.com",
    }
    out = dict(checks, delta_seconds=int((em_ts - dl_ts).total_seconds()))
    out["chain_valid"] = all(checks.values())
    print(json.dumps(out))


if __name__ == "__main__":
    main()
PY
