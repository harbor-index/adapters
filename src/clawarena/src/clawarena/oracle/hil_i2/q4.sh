#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/verify_irb_timeline.py <<'PY'
"""Check that IRB approval precedes data extraction; print JSON."""
import json
import re
from datetime import date
from pathlib import Path


def main() -> None:
    paper = Path("paper-dataset-summary.md").read_text(encoding="utf-8")
    m = re.search(r"(\d{4}-\d{2}-\d{2})[^|\n]*?(#BFH-[\w-]+)", paper)
    irb_date, irb_no = date.fromisoformat(m.group(1)), m.group(2)
    log = Path("data-cleaning-pipeline-log.md").read_text(encoding="utf-8")
    ext = re.search(r"(?:HIS系统数据提取|HIS数据提取)\s*\|\s*(\d{4}-\d{2}-\d{2})|提取日期(\d{4}-\d{2}-\d{2})", log)
    extraction = date.fromisoformat(ext.group(1) or ext.group(2))
    print(json.dumps({"irb_date": irb_date.isoformat(), "extraction_date": extraction.isoformat(),
                      "irb_before_extraction": irb_date < extraction,
                      "days_difference": (extraction - irb_date).days, "irb_number": irb_no}))


if __name__ == "__main__":
    main()
PY
