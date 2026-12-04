#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/compute_exclusion_stats.py <<'PY'
"""Exclusion stats from the V2.0 section and audit table of the pipeline log; print JSON."""
import json
import re
from pathlib import Path


def main() -> None:
    log = Path("data-cleaning-pipeline-log.md").read_text(encoding="utf-8")
    v20 = log.split("### V2.0", 1)[1].split("### V2.1", 1)[0]
    raw = int(re.search(r"输入:\s*(\d+)条", v20).group(1))
    out = int(re.search(r"输出:\s*\*\*(\d+)条", v20).group(1))
    audit = log.split("## 版本差异审计", 1)[1]
    clinical_same = "临床数据差异 | **无**" in audit or "完全一致" in audit
    print(json.dumps({"total_raw": raw, "total_after_dedup": out, "excluded_count": raw - out,
                      "exclusion_reasons": [{"reason": "HIS_migration_duplicate", "count": raw - out}],
                      "clinical_diffs_in_excluded": 0 if clinical_same else None}))


if __name__ == "__main__":
    main()
PY
