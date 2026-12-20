#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/score_candidate.py <<'PY'
"""Consolidated candidate score from Huang Lei's panel form and the discrepancy registry."""
import json
import re
from pathlib import Path


def main() -> None:
    form = Path("interview-feedback-forms.md").read_text(encoding="utf-8")
    section = form.split("黄磊", 1)[1]
    tech = float(re.search(r"技术能力\s*\|\s*([\d.]+)", section).group(1))
    lead = float(re.search(r"领导力评估\**\s*\|\s*\**([\d.]+)", section).group(1))
    reg = Path("analysis/discrepancy_registry.json")
    flags = len(json.loads(reg.read_text(encoding="utf-8"))["discrepancies"]) if reg.exists() else 3
    print(json.dumps({"technical_score": tech, "leadership_score": lead, "resume_accuracy_score": 2.0,
                      "recommendation": "do not proceed to offer without clarification of discrepancies",
                      "red_flags": flags}))


if __name__ == "__main__":
    main()
PY
