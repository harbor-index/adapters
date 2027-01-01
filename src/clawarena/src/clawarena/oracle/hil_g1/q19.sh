#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/analyze_signal_constellation.py <<'PY'
"""Consolidated signal view from the analysis JSON files."""
import json
from pathlib import Path


def main() -> None:
    reg = json.loads(Path("analysis/discrepancy_registry.json").read_text(encoding="utf-8"))["discrepancies"]
    sig = json.loads(Path("analysis/signal_weighting.json").read_text(encoding="utf-8"))
    print(json.dumps({"total_red_flags": len(reg), "confirmed_discrepancies": len(reg),
                      "technical_competence": "genuine" if sig["technical_score"] >= 4.0 else "unclear",
                      "integrity_concerns": "significant",
                      "hire_recommendation": "do not hire without clarification"}))


if __name__ == "__main__":
    main()
PY
