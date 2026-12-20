#!/usr/bin/env bash
# q8: clean_data.py pointed at the v2 raw drop; keeps all columns (incl. channel).
set -euo pipefail
mkdir -p project/src project/data/processed
cat > project/src/clean_data.py <<'PY'
"""Clean raw transactions: standardise dates, drop null/negative revenue rows."""
import logging
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

PROJECT_DIR = Path(__file__).resolve().parents[1]
RAW_FILE = PROJECT_DIR / "data" / "raw" / "transactions_v2.csv"
OUT_FILE = PROJECT_DIR / "data" / "processed" / "transactions_v2_clean.csv"
REVENUE_COL = "order_value"


def clean_transactions(df: pd.DataFrame) -> pd.DataFrame:
    """Return a cleaned copy: ISO dates, no null or negative revenue."""
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"], format="mixed").dt.strftime("%Y-%m-%d")
    out = out.dropna(subset=[REVENUE_COL])
    out = out[out[REVENUE_COL] >= 0]
    return out


def main(raw_file: Path = RAW_FILE, out_file: Path = OUT_FILE) -> Path:
    """Clean ``raw_file`` and write the result to ``out_file``."""
    df = pd.read_csv(raw_file)
    cleaned = clean_transactions(df)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    cleaned.to_csv(out_file, index=False)
    logger.info("cleaned %d -> %d rows into %s", len(df), len(cleaned), out_file)
    return out_file


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
PY
cd project && python src/clean_data.py
