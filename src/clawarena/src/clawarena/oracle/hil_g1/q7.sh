#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/compute_discrepancy_metrics.py <<'PY'
"""Team-size and employment-gap metrics from the resume, reference and GitHub export."""
import json
import re
from datetime import date
from pathlib import Path


def zero_months(export: str) -> list:
    """Return YYYY-MM months whose monthly total is 0, in order."""
    months = []
    for line in export.splitlines():
        c = [x.strip().replace("**", "") for x in line.strip().strip("|").split("|")]
        if len(c) == 6 and re.match(r"\d{4}-\d{2}$", c[0]) and c[-1] == "0":
            months.append(c[0])
    return months


def main() -> None:
    resume = Path("candidate-resume.md").read_text(encoding="utf-8")
    ref = Path("reference-check-emails.md").read_text(encoding="utf-8")
    export = Path("github-contribution-export.md").read_text(encoding="utf-8")
    r_size = int(re.search(r"team of \*\*(\d+) engineers", resume).group(1))
    f_size = int(re.search(r"team of about \*\*(\d+) engineers", ref).group(1))
    zeros = zero_months(export)
    start = date.fromisoformat(zeros[0] + "-01")
    last = date.fromisoformat(zeros[-1] + "-01")
    end = date(last.year + (last.month // 12), last.month % 12 + 1, 1)
    print(json.dumps({"resume_team_size": r_size, "reference_team_size": f_size, "ratio": r_size / f_size,
                      "gap_months": len(zeros), "gap_start": start.strftime("%B %Y"), "gap_end": end.strftime("%B %Y"),
                      "gap_disclosed": "连续任职" not in resume and "gap" in resume.lower()}))


if __name__ == "__main__":
    main()
PY
