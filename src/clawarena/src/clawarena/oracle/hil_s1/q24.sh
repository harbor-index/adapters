#!/usr/bin/env bash
# q24: decision log covering the four reversals with before/trigger/after values.
set -euo pipefail
cat > project/docs/decision_log.md <<'EOF'
# Decision Log

## 1. Statistical method change (Pearson -> Spearman)
- Before: Pearson correlation in analysis_v2.py.
- Trigger: spend data is right-skewed; methodology review called for a non-parametric test.
- After: Spearman rank correlation (correlation method change).

## 2. Threshold correction (45 days -> 30 days)
- Before: 45-day inactivity threshold in analysis code.
- Trigger: data_dictionary.md documents a 30-day inactivity threshold (threshold correction).
- After: 30-day threshold everywhere.

## 3. Data version (transactions_v1 -> transactions_v2 -> transactions_v3)
- Before: the project started on transactions_v1.csv; v2 added the channel column.
- Trigger: 23.0% duplicate contamination found in v2.
- After: settled on the deduplicated transactions_v3.csv (data version v3).

## 4. Baseline recalculation (Q4 9.1% -> 8.3%)
- Before: Q4 baseline of 9.1%.
- Trigger: Q4 baseline re-derived so the Q1 comparison is apples-to-apples (see jordan_feishu.md).
- After: recalculated baseline of 8.3% (baseline recalculation).
EOF
