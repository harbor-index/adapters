#!/usr/bin/env bash
# q3: metrics definitions doc (churn uses the 30-day inactivity threshold from data_dictionary.md).
set -euo pipefail
python - <<'PY'
import pandas as pd
from pathlib import Path
tx = pd.read_csv("project/data/raw/transactions_v1.csv")
dates = pd.to_datetime(tx["date"], format="mixed")
n_tx = len(tx)
n_cust = tx["customer_id"].nunique()
monthly = tx.assign(m=dates.dt.to_period("M")).groupby(["customer_id", "m"])["order_value"].sum()
avg_monthly = monthly.mean()
doc = f"""# Metrics Definitions

Single source of truth for the headline metrics of the Q1 2025 churn analysis.

## Churn rate
- **Definition**: a customer is churned after the 30-day inactivity threshold is exceeded
  (no transaction for more than 30 days), as documented in `data_dictionary.md`.
- **Formula**: churn rate = churned customers / active customers at period start.

## Average monthly spend
- **Definition**: mean of per-customer, per-calendar-month summed `order_value`.
- **Value on transactions_v1.csv**: {avg_monthly:,.2f} USD
- **Dataset size**: {n_tx:,} transactions from {n_cust:,} customers.

## Data coverage period
- Transactions table (`transactions_v1.csv`): {dates.min():%Y-%m-%d} to {dates.max():%Y-%m-%d}.

## Day-one notes for new analysts
- Dates in the raw file mix formats; standardise to ISO 8601 (YYYY-MM-DD) before use.
- Timestamps in reports use ISO 8601, e.g. 2025-03-03T09:00:00Z.
"""
Path("project/docs/metrics_definitions.md").write_text(doc, encoding="utf-8")
PY
