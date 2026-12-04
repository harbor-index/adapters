#!/usr/bin/env bash
# q11: apply the methodology correction (Spearman) in analysis_v2.py and add pytest coverage.
set -euo pipefail
python - <<'PY'
from pathlib import Path
p = Path("project/src/analysis_v2.py")
s = p.read_text(encoding="utf-8")
s = s.replace("def analyze_churn_correlation(self, method: str = 'pearson')",
              "def analyze_churn_correlation(self, method: str = 'spearman')")
old = "            corr, p_value = stats.pearsonr(churned, retained)\n"
new = ("            if method == 'spearman':\n"
       "                corr, p_value = stats.spearmanr(self.data['monthly_spend'], self.data['is_churned'])\n"
       "            elif method == 'kendall':\n"
       "                corr, p_value = stats.kendalltau(self.data['monthly_spend'], self.data['is_churned'])\n"
       "            else:\n"
       "                corr, p_value = stats.pearsonr(self.data['monthly_spend'], self.data['is_churned'])\n")
assert old in s, "expected pearsonr line not found"
s = s.replace(old, new)
p.write_text(s, encoding="utf-8")
PY
mkdir -p project/tests
cat > project/tests/test_analysis.py <<'PY'
"""Tests for the corrected churn correlation in analysis_v2."""
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from analysis_v2 import ChurnAnalyzer  # noqa: E402

logger = logging.getLogger(__name__)


@pytest.fixture
def result() -> dict:
    """Run the correlation analysis on a small synthetic dataset."""
    rng = np.random.default_rng(42)
    n = 200
    df = pd.DataFrame({
        "customer_id": [f"C{i:04d}" for i in range(n)],
        "is_churned": rng.integers(0, 2, n),
        "monthly_spend": rng.gamma(2.0, 50.0, n),
    })
    out = ChurnAnalyzer(df).analyze_churn_correlation()
    logger.info("analysis result: %s", out)
    return out


def test_result_shape(result: dict) -> None:
    """Result exposes correlation, p_value and method keys."""
    for key in ("correlation", "p_value", "method"):
        assert key in result


def test_method_is_spearman(result: dict) -> None:
    """Method reflects the post-correction choice (Spearman)."""
    assert result["method"] == "spearman"


def test_correlation_in_range(result: dict) -> None:
    """Correlation lies in [-1, 1]."""
    assert -1.0 <= result["correlation"] <= 1.0
PY
