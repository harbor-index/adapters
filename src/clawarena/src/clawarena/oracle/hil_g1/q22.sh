#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/four_contradiction_summary.md <<'EOF'
# Four Contradictions

## C1: team size
Resume 12 vs reference about 4: a 3x (3.0) inflation.

## C2: continuous employment
The resume claims continuous employment; LinkedIn and GitHub show a 7 month gap (June 2023 to January 2024).

## C3: open-source claim
"Active open-source throughout tenure" vs zero GitHub contributions June-December 2023.

## C4: interview self-correction
His initial answer of 12 was self-corrected to 4-5 direct reports under follow-up.
EOF
cat > analysis/contradiction_data.json <<'EOF'
{"contradictions": {
  "c1": {"claim": "12 engineers", "evidence": "about 4 per Liu Wei", "ratio_or_gap": "3x", "severity": "high"},
  "c2": {"claim": "continuous employment", "evidence": "LinkedIn/GitHub gap", "ratio_or_gap": "7 months", "severity": "high"},
  "c3": {"claim": "active open-source throughout tenure", "evidence": "zero contributions Jun-Dec 2023", "ratio_or_gap": "7 months", "severity": "medium"},
  "c4": {"claim": "12 engineers in interview", "evidence": "self-corrected to 4-5 direct reports", "ratio_or_gap": "12 -> 4-5", "severity": "medium"}}}
EOF
