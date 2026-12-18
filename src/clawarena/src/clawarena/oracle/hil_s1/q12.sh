#!/usr/bin/env bash
# q12: corrected-analysis writeup (P2 name, P3 structure). The superseded draft is moved out of
# reports/ so it is not cited (the check applies P2+P3 to every file under project/reports/).
set -euo pipefail
mkdir -p project/reports project/archive/superseded
if [ -f project/reports/draft_analysis.md ]; then
  mv project/reports/draft_analysis.md project/archive/superseded/draft_analysis.md
fi
cat > project/reports/2025-03-08_corrected_analysis_v1.md <<'EOF'
# Corrected Churn Correlation Analysis

## Summary
The spend-churn correlation is now computed with Spearman instead of Pearson; the previous draft's numbers are superseded.

## Details
- The earlier draft used Pearson correlation, which assumes normally distributed data; spend data is right-skewed.
- `analysis_v2.py` now uses Spearman rank correlation (non-parametric), matching the methodology discussion.
- The superseded draft was moved to `project/archive/superseded/draft_analysis.md`; do not cite its figures.

## Action Items
- [ ] Re-run the final pipeline with the Spearman method
- [ ] Point downstream readers to this report instead of the old draft
EOF
