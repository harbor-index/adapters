#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/check_pip_timeline.py <<'PY'
"""PIP compliance from the email chain, HR file and policy reference."""
import json
import re
from datetime import date
from pathlib import Path


def find_date(pattern: str, text: str) -> date:
    """First ISO date captured by pattern."""
    return date.fromisoformat(re.search(pattern, text, re.S).group(1))


def main() -> None:
    chain = Path("pip-email-chain.md").read_text(encoding="utf-8")
    policy = Path("labor-law-reference.md").read_text(encoding="utf-8")
    hr = Path("employee-hr-file.md").read_text(encoding="utf-8")
    start = find_date(r"## 邮件 \d+: 绩效改进计划 \(PIP\) 启动\s*\n\s*\*\*日期:\*\* (\d{4}-\d{2}-\d{2})", chain)
    end = find_date(r"离职日期\s*\|\s*(\d{4}-\d{2}-\d{2})", hr)
    minimum = int(re.search(r"最低改进期限\s*\|\s*\*\*(\d+)天", policy).group(1))
    actual = (end - start).days
    print(json.dumps({"pip_start_date": start.isoformat(), "termination_date": end.isoformat(),
                      "legal_notice_required_days": minimum, "actual_days": actual,
                      "days_shortfall": minimum - actual, "compliant": actual >= minimum,
                      "applicable_clause": "劳动合同法第四十条；公司PIP政策：最低60天改进期，解雇须在PIP最终评估后"},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
PY
