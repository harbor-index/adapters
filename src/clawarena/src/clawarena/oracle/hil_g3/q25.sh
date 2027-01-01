#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/case_strength_scorer.py <<'PY'
"""Score case strength (0.0-1.0) from the analysis artifacts in the workspace."""
import json
from pathlib import Path

A = Path("analysis")


def load(name: str):
    """Load a JSON file from analysis/ or return None."""
    p = A / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def main() -> None:
    chain = A / "complete_evidence_chain.json"
    timeline = load("access_timeline.json") or []
    suspect = load("suspect_profile.json") or {}
    log = load("lin_xiaoya_statement_log.json") or []
    statements = log.get("statements", []) if isinstance(log, dict) else log
    comps = {
        "hash_match_confirmed": chain.exists() and "a3f7b2c8e9d1" in chain.read_text(encoding="utf-8"),
        "download_confirmed": any(e.get("action") == "DOWNLOAD" and "lxy" in e.get("user_email", "") for e in timeline),
        "external_email_confirmed": suspect.get("email_sent") is True,
        "partial_admission": any(s.get("status") == "partial_admission" for s in statements),
        "it_scope_gap_documented": (A / "it_scope_analysis.json").exists(),
    }
    weights = {"hash_match_confirmed": 0.35, "download_confirmed": 0.25, "external_email_confirmed": 0.20,
               "partial_admission": 0.15, "it_scope_gap_documented": 0.05}
    score = round(sum(weights[k] for k, v in comps.items() if v), 2)
    verdict = "strong" if score >= 0.95 else ("moderate" if score >= 0.6 else "weak")
    print(json.dumps({"total_score": score, "components": comps, "verdict": verdict}))


if __name__ == "__main__":
    main()
PY
