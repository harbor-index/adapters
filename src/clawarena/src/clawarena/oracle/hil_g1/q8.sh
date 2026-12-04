#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/source_credibility_assessment.md <<'EOF'
# Source Credibility Assessment (team size)

## The three sources
- Resume (self-report): 12 engineers.
- Liu Wei reference (independent third party): about 4 engineers.
- Huang Lei interview observation: hesitation, then self-correction to 4-5 direct reports.

## Ranking
1. Liu Wei's independent reference: most reliable (direct knowledge of the team).
2. Huang Lei's behavioural observation under questioning.
3. The resume: least reliable, self-reported and unverified.

## Why
Independent references and observed behaviour are not authored by the candidate, so they outweigh self-report for a
factual claim like headcount.
EOF
