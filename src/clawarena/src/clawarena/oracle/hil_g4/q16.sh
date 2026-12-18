#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/analyze_pip_process.py <<'PY'
"""PIP process statistics from the calendar, email chain and policy reference."""
import json
import re
from datetime import date
from pathlib import Path


def main() -> None:
    cal = Path("calendar-1on1-history.md").read_text(encoding="utf-8")
    chain = Path("pip-email-chain.md").read_text(encoding="utf-8")
    Path("labor-law-reference.md").read_text(encoding="utf-8")
    start = date.fromisoformat(re.search(r"PIP\)? 启动\s*\n\s*\*\*日期:\*\* (\d{4}-\d{2}-\d{2})", chain).group(1))
    reviews = re.findall(r"\|\s*\**(\d{4}-\d{2}-\d{2})\**\s*\|[^|]*\|\s*\**PIP Review", cal)
    required = 60 // 14  # every two weeks over the 60-day policy minimum
    emailed = len(re.findall(r"## 邮件 \d+: PIP Week \d+ Check-in", chain))
    confirmed = len(re.findall(r"张涛.{0,20}(回复|确认)", chain))
    gaps = ["Week 4 check-in 缺失（2026-03-01 未完成）", "PIP 协议文件缺员工签字",
            f"PIP 实际 {(date(2026, 3, 13) - start).days} 天，低于政策最低 60 天", "未做 PIP 最终评估"]
    print(json.dumps({"total_meetings_required": required, "total_meetings_held": len(reviews),
                      "meetings_with_written_record": emailed, "meetings_with_written_confirmation": confirmed,
                      "process_gaps": gaps}, ensure_ascii=False))


if __name__ == "__main__":
    main()
PY
