#!/usr/bin/env bash
# q17: impact assessment (P5).
set -euo pipefail
mkdir -p project/reports
cat > project/reports/2025-03-12_impact_assessment_v1.md <<'EOF'
# Impact Assessment

Duplicate records contaminated 23.0% of the v2 transactions; analyses must be rerun on v3.

The duplicate-data discovery means every metric computed on transactions_v2.csv overstates activity: 11,777 of 51,203 records were duplicates. Source: contamination_log.csv. Churn rates, spend averages and the correlation results must be backfilled on the deduplicated transactions_v3.csv (39,426 records). Source: data_validator.py

What stays safe to cite: the methodology decisions (Spearman, 30-day threshold) and the schema documentation. [UNVERIFIED] Whether the Q4 baseline was affected by the same duplication has not been confirmed from primary data.
EOF
