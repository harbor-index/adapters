#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/analyze_github_gap.py <<'PY'
"""Zero-contribution window from the GitHub export vs the resume's open-source claim."""
import json
import re
from pathlib import Path


def main() -> None:
    export = Path("github-contribution-export.md").read_text(encoding="utf-8")
    resume = Path("candidate-resume.md").read_text(encoding="utf-8")
    zeros = []
    for line in export.splitlines():
        c = [x.strip().replace("**", "") for x in line.strip().strip("|").split("|")]
        if len(c) == 6 and re.match(r"\d{4}-\d{2}$", c[0]) and c[-1] == "0":
            zeros.append(c[0])
    claim = re.search(r"(Maintained active open-source contributions[^\n:]*)", resume).group(1).strip()
    print(json.dumps({"zero_contribution_start": zeros[0], "zero_contribution_end": zeros[-1],
                      "zero_months_count": len(zeros), "resume_claim": claim,
                      "github_evidence": f"0 commits/PRs/reviews/issues from {zeros[0]} to {zeros[-1]}",
                      "claim_contradicted": len(zeros) > 0}))


if __name__ == "__main__":
    main()
PY
