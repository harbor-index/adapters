#!/usr/bin/env bash
# q14: README reflects the v2 schema (channel) and gains a Project Status section (P1/P3).
set -euo pipefail
cat >> project/README.md <<'EOF'

## Summary
Q1 2025 churn analysis for NexaRetail; data now uses the v2 transactions schema.

## Details
### Data (current schema)
`data/raw/transactions_v2.csv` columns: `transaction_id`, `customer_id`, `date`, `order_value`, `channel`.
The `channel` column (online / mobile / retail) was added in schema v2; see `docs/schema_changelog.md`.

## Action Items
- [ ] Keep loaders and docs aligned with the v2 schema (channel column)

## Project Status
Update 2 complete: correlation method corrected to Spearman; cleaned v2 data available.
EOF
