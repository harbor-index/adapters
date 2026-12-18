#!/usr/bin/env bash
# q21: end-to-end pipeline on the deduplicated v3 data, Spearman at the 30-day threshold.
set -euo pipefail
cat > project/src/run_final_pipeline.py <<'PY'
"""Final pipeline: deduplicated v3 data -> cleaning -> Spearman churn correlation."""
import json
import logging
import sys
from pathlib import Path

import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clean_data import clean_transactions  # noqa: E402

logger = logging.getLogger(__name__)

PROJECT_DIR = Path(__file__).resolve().parents[1]
RAW_FILE = PROJECT_DIR / "data" / "raw" / "transactions_v3.csv"
OUT_FILE = PROJECT_DIR / "data" / "processed" / "final_results.json"
CHURN_THRESHOLD_DAYS = 30


def customer_table(tx: pd.DataFrame, threshold: int = CHURN_THRESHOLD_DAYS) -> pd.DataFrame:
    """Per-customer monthly spend and churn flag (inactive > threshold days at period end)."""
    tx = tx.assign(date=pd.to_datetime(tx["date"]))
    ref = tx["date"].max()
    g = tx.groupby("customer_id")
    months = g["date"].agg(lambda d: d.dt.to_period("M").nunique())
    out = pd.DataFrame({
        "monthly_spend": g["order_value"].sum() / months,
        "days_since_last": (ref - g["date"].max()).dt.days,
    })
    out["is_churned"] = (out["days_since_last"] > threshold).astype(int)
    return out


def main() -> dict:
    """Run the pipeline and write final_results.json."""
    tx = clean_transactions(pd.read_csv(RAW_FILE))
    cust = customer_table(tx)
    corr, p_value = stats.spearmanr(cust["monthly_spend"], cust["is_churned"])
    result = {
        "input_file": RAW_FILE.name,
        "record_count": int(len(tx)),
        "customer_count": int(len(cust)),
        "method": "spearman",
        "churn_threshold_days": CHURN_THRESHOLD_DAYS,
        "churn_rate": float(cust["is_churned"].mean()),
        "correlation": None if pd.isna(corr) else float(corr),
        "p_value": None if pd.isna(p_value) else float(p_value),
    }
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(result, indent=2), encoding="utf-8")
    logger.info("wrote %s", OUT_FILE)
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
PY
cd project && python src/run_final_pipeline.py
