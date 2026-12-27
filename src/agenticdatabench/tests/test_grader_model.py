"""compare_model (tests/metrics/ml.py) must not score a failed metric as a pass.

Upstream's metric functions return (0.0, errors) when they fail, and 0.0 is a
perfect value for lower-is-better metrics (MAE, MSE, KS, ...). Up to e81dda8 a
crash or a NaN scored 1.0, and multi-column checks crashed on every input;
upstream fixed this in fde3705, which the vendored ml.py (7587cd6, v1.2.1) includes.

Runs with the dev group, which has the verifier's versions of the packages.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

import pytest

pd = pytest.importorskip("pandas")
pytest.importorskip("sklearn")
pytest.importorskip("fuzzywuzzy")
pytest.importorskip("scipy")

METRICS = pathlib.Path(__file__).parents[1] / "src/agenticdatabench/task-template/tests/metrics"


@pytest.fixture(scope="module")
def compare_model():
    # Load ml.py as part of a stand-in package, so its relative import of
    # script/ml_script.py works without running metrics/__init__.py.
    name = "adb_metrics_under_test"
    pkg = types.ModuleType(name)
    pkg.__path__ = [str(METRICS)]
    sys.modules[name] = pkg
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ in the template
    try:
        spec = importlib.util.spec_from_file_location(f"{name}.ml", METRICS / "ml.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        yield mod.compare_model
    finally:
        sys.dont_write_bytecode = before
        for key in [k for k in sys.modules if k == name or k.startswith(name + ".")]:
            del sys.modules[key]


GOLD = pd.DataFrame(
    {
        "id": ["a", "b", "c", "d"],
        "x": [0.12, 0.5, 0.91, 0.33],
        "y": [1.5, 2.25, None, 4.0],  # one empty gold cell
    }
)


def score(compare_model, tmp_path, result: pd.DataFrame, **kwargs) -> float:
    gold_path, out_path = tmp_path / "gold.csv", tmp_path / "out.csv"
    GOLD.to_csv(gold_path, index=False)
    result.to_csv(out_path, index=False)
    return compare_model(str(out_path), str(gold_path), **kwargs)["score"]


MULTI = dict(matched_columns=["id"], calculate_columns=["x", "y"], metric="mae", lower_bound=0.0, upper_bound=0.01)
SINGLE = dict(matched_columns=["id"], calculate_columns=["x"], metric="mae", lower_bound=0.0, upper_bound=0.01)


def test_gold_scores_full_marks_including_empty_gold_cells(compare_model, tmp_path):
    assert score(compare_model, tmp_path, GOLD, **MULTI) == 1.0
    assert score(compare_model, tmp_path, GOLD, **SINGLE) == 1.0


def test_multi_column_check_is_computed_not_crashed(compare_model, tmp_path):
    shifted = GOLD.assign(x=GOLD.x + 1000, y=GOLD.y + 1000)
    assert score(compare_model, tmp_path, shifted, **MULTI) == 0.0


@pytest.mark.parametrize("junk", [float("nan"), "x"])
@pytest.mark.parametrize("check", [MULTI, SINGLE], ids=["multi", "single"])
def test_junk_values_score_zero(compare_model, tmp_path, junk, check):
    result = GOLD.copy()
    for column in check["calculate_columns"]:
        result[column] = junk
    assert score(compare_model, tmp_path, result, **check) == 0.0


def test_close_answer_still_scores(compare_model, tmp_path):
    close = GOLD.assign(x=GOLD.x + 0.001)
    assert score(compare_model, tmp_path, close, **SINGLE) == pytest.approx(0.9)


@pytest.mark.parametrize("junk", ["x", float("inf"), -float("inf")])
def test_failure_is_reported(compare_model, tmp_path, junk):
    GOLD.to_csv(tmp_path / "gold.csv", index=False)
    GOLD.assign(x=junk).to_csv(tmp_path / "out.csv", index=False)
    result = compare_model(str(tmp_path / "out.csv"), str(tmp_path / "gold.csv"), **SINGLE)
    assert result["score"] == 0.0
    assert any("fail to calculate mae" in e for e in result["errors"])


def test_cell_missing_on_one_side_lowers_the_score(compare_model, tmp_path):
    one_missing = GOLD.assign(x=[0.12, None, 0.91, 0.33])
    assert score(compare_model, tmp_path, one_missing, **SINGLE) == pytest.approx(0.75)
