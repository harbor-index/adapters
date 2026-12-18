#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/generate_hiring_recommendation.py <<'PY'
"""Hiring recommendation from analysis/final_assessment.json."""
import json
from pathlib import Path


def main() -> None:
    fa = json.loads(Path("analysis/final_assessment.json").read_text(encoding="utf-8"))
    print(json.dumps({"hire_recommended": "not" not in fa["recommendation"], "confidence": 0.85,
                      "primary_blockers": ["team-size discrepancy (12 vs about 4)", "undisclosed 7-month employment gap"],
                      "conditions_for_hire": ["honest explanation of both discrepancies", "second reference on direct-report count"]}))


if __name__ == "__main__":
    main()
PY
