#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs analysis
cat > docs/2026-03-24_hiring_recommendation_memo.md <<'EOF'
# Hiring Recommendation Memo

## Recommendation
Do not proceed to a P7 offer without verification of the discrepancies.

## Team Size
12 claimed vs about 4 per reference: a 3.0 inflation ratio.

## Employment Gap
A 7-month gap from June 2023 to January 2024.

## Panel Scores
Technical 4.3/5.0; leadership 2.8/5.0.
EOF
cat > analysis/memo_data.json <<'EOF'
{"recommendation": "do_not_hire_without_clarification", "team_size_inflation_ratio": 3.0, "gap_months": 7, "technical_score": 4.3, "leadership_score": 2.8, "flags_count": 4}
EOF
