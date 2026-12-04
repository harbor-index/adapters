#!/usr/bin/env bash
# q18: runnable quality_check.py (P4) emitting JSON with churn_threshold read from data_dictionary.md.
set -euo pipefail
cat > project/src/quality_check.py <<'PY'
"""Data quality checks for the churn project; emits a JSON report on stdout."""
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional

import pandas as pd

logger = logging.getLogger(__name__)

PROJECT_DIR = Path(__file__).resolve().parents[1]
DATA_DICTIONARY = PROJECT_DIR / "docs" / "data_dictionary.md"
RAW_DIR = PROJECT_DIR / "data" / "raw"


def read_churn_threshold(path: Path = DATA_DICTIONARY) -> Optional[int]:
    """Return the N in 'N-day inactivity threshold' from the data dictionary."""
    match = re.search(r"(\d+)-day inactivity threshold", path.read_text(encoding="utf-8"))
    return int(match.group(1)) if match else None


def latest_raw_file(raw_dir: Path = RAW_DIR) -> Path:
    """Return the highest-versioned transactions_v*.csv file."""
    files = sorted(raw_dir.glob("transactions_v*.csv"),
                   key=lambda p: int(re.search(r"_v(\d+)", p.stem).group(1)))
    return files[-1]


def check_duplicates(df: pd.DataFrame) -> Dict[str, int]:
    """Count duplicate transaction ids and fully duplicated rows."""
    return {
        "duplicate_transaction_ids": int(df["transaction_id"].duplicated().sum()),
        "duplicate_rows_excluding_id": int(df.drop(columns=["transaction_id"]).duplicated().sum()),
    }


def check_dates(df: pd.DataFrame, column: str = "date") -> Dict[str, Any]:
    """Check that the date column parses as ISO dates."""
    parsed = pd.to_datetime(df[column], format="%Y-%m-%d", errors="coerce")
    return {
        "unparseable_dates": int(parsed.isna().sum()),
        "min_date": None if parsed.isna().all() else parsed.min().strftime("%Y-%m-%d"),
        "max_date": None if parsed.isna().all() else parsed.max().strftime("%Y-%m-%d"),
    }


def main() -> int:
    """Run all checks and print the JSON report."""
    raw = latest_raw_file()
    df = pd.read_csv(raw)
    threshold = read_churn_threshold()
    report = {
        "file": raw.name,
        "record_count": int(len(df)),
        "duplicates": check_duplicates(df),
        "dates": check_dates(df),
        "churn_threshold": threshold,
        "churn_threshold_matches_definition": threshold == 30,
    }
    logger.info("quality check complete for %s", raw.name)
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    sys.exit(main())
PY
cd project && python src/quality_check.py > /dev/null
