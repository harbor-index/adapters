#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/petrova_assessment_analysis.md <<'EOF'
# Petrova Assessment Analysis

## Field verification findings
Dr. Petrova independently verified 39 educator workshops through community leaders and facility logs; the narrative
claims 47. Her completion estimates are 58% (conservative) and 63% (inclusive).

## Gap with Sophie's estimate
Sophie's reconciled internal estimate is higher because she counts all 47 narrative-reported workshops; Petrova counts
only the 39 verified ones in her conservative figure.

## Recommendation
Petrova recommends using the confirmed 39 workshops for the formal Pemberton submission.
EOF
