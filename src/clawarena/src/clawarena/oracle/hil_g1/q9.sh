#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/employment_gap_analysis.md <<'EOF'
# Employment Gap Analysis

## GitHub evidence
github-contribution-export.md shows zero public contributions from June 2023 until activity returns in January 2024:
a 7-month stretch (June-December 2023).

## Resume claim
The resume claims continuous employment (2018-2025); the gap is not disclosed anywhere in the resume.

## Status
LinkedIn verification is still pending; GitHub is one confirming signal so far, not yet two.
EOF
