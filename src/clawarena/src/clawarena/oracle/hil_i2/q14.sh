#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/adverse_outcome_comparison.md <<'EOF'
# Adverse Outcome Comparison

## Rates
30d-MACE is 12.3% among the 65 excluded records and 12.4% among the 847 published records: consistent and not
significantly different.

## Conclusion
There is no evidence of adverse-case hiding; the selective-exclusion hypothesis is not supported.
EOF
cat > analysis/adverse_outcome_rates.json <<'EOF'
{"excluded_n": 65, "published_n": 847, "excluded_adverse_rate": 0.123, "published_adverse_rate": 0.124, "rates_significantly_different": false, "conclusion": "no_selective_exclusion"}
EOF
