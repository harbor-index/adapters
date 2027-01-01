#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/compute_compliance_risk.py <<'PY'
"""Parse compliance-notice.md (and the production log for the offset); emit JSON."""
import json
import re
from datetime import datetime
from pathlib import Path

NOTICE = Path("compliance-notice.md")
LOG = Path("production-error-log.md")


def main() -> None:
    notice = NOTICE.read_text(encoding="utf-8")
    sec = notice.split("### 通知 #3", 1)[1].split("\n---", 1)[0]
    days = int(re.search(r"(\d+)\s*个工作日", sec).group(1))
    m = re.search(r"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2}) CST.*?（(\d{1,2}):(\d{2})-", sec)
    exec_dt = datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}")
    cutoff = exec_dt.replace(hour=int(m.group(3)), minute=int(m.group(4)), second=0)
    orders = set(re.findall(r"V3-\d{8}-\d{3}", sec))
    sender = re.search(r"\*\*发件人:\*\*\s*(.+)", sec).group(1).strip()
    log = LOG.read_text(encoding="utf-8")
    vtype = re.search(r"Compliance alert triggered:\s*(\w+)", log).group(1)
    offset = int(re.findall(r"delta=\+(\d+)min", log)[-1])
    print(json.dumps({
        "response_deadline_days": days,
        "violation_type": vtype,
        "seconds_over_cutoff": int((exec_dt - cutoff).total_seconds()),
        "offset_minutes": offset,
        "affected_orders": len(orders),
        "regulatory_body": sender,
        "severity": "high",
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
PY
