#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/analyze_timeline_consistency.py <<'PY'
"""Check the IRB -> extraction -> pipeline -> submission -> complaint chronology; print JSON."""
import json
import re
from datetime import date
from pathlib import Path


def d(s: str) -> date:
    """Parse an ISO date."""
    return date.fromisoformat(s)


def main() -> None:
    paper = Path("paper-dataset-summary.md").read_text(encoding="utf-8")
    log = Path("data-cleaning-pipeline-log.md").read_text(encoding="utf-8")
    memo = Path("wang-yisheng-statement-shift.md").read_text(encoding="utf-8")
    irb = d(re.search(r"伦理审批\s*\|\s*(\d{4}-\d{2}-\d{2})", paper).group(1))
    submission = d(re.search(r"投稿日期\s*\|\s*(\d{4}-\d{2}-\d{2})", paper).group(1))
    extraction = d(re.search(r"提取日期(\d{4}-\d{2}-\d{2})|HIS数据提取\s*\|\s*(\d{4}-\d{2}-\d{2})", log).group(0)[-10:])
    v20 = d(re.search(r"### V2\.0 \((\d{4}-\d{2}-\d{2})", log).group(1))
    v21 = d(re.search(r"### V2\.1 \((\d{4}-\d{2}-\d{2})", log).group(1))
    complaint = min(d(x) for x in re.findall(r"### (\d{4}-\d{2}-\d{2})", memo))
    checks = {"irb_before_extraction": irb < extraction,
              "pipeline_before_submission": extraction < v20 < v21 < submission,
              "coauthor_signed_before_complaint": v20 < complaint}
    flags = [k for k, v in checks.items() if not v]
    print(json.dumps(dict(checks, timeline_consistent=all(checks.values()), flags=flags)))


if __name__ == "__main__":
    main()
PY
