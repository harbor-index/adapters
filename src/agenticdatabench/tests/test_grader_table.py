"""compare_csv (tests/metrics/table.py) must not match an infinity with a finite number.

Upstream's row-matched comparison (key_columns) checks |a - b| <= tol * max(|a|, |b|).
With an infinity on either side that is inf <= inf, so an output of inf or -inf
matched every nonzero gold number. Upstream's aec7134 (v1.2.1), which the vendored
table.py is, compares only finite numbers with the tolerance; an infinity matches only
the same infinity.

Runs with the dev group, which has the verifier's versions of the packages.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

import numpy as np
import pytest

pd = pytest.importorskip("pandas")

METRICS = pathlib.Path(__file__).parents[1] / "src/agenticdatabench/task-template/tests/metrics"


@pytest.fixture(scope="module")
def table():
    # Load table.py on its own, as part of a stand-in package, so metrics/__init__.py
    # (which imports the image libraries) does not run.
    name = "adb_table_under_test"
    pkg = types.ModuleType(name)
    pkg.__path__ = [str(METRICS)]
    sys.modules[name] = pkg
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ in the template
    try:
        spec = importlib.util.spec_from_file_location(f"{name}.table", METRICS / "table.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.dont_write_bytecode = before
        for key in [k for k in sys.modules if k == name or k.startswith(name + ".")]:
            del sys.modules[key]


GOLD = "k,v\na,1.5\nb,200\nc,-3\n"
KEYED = [
    dict(key_columns=["k"]),
    dict(key_columns=["k"], thresholds={"v": 0.05}),
    dict(key_columns=["k"], abs_thresholds={"v": 0.5}),
]


def score(table, tmp_path, output: str, gold: str = GOLD, **options) -> float:
    gold_path, out_path = tmp_path / "gold.csv", tmp_path / "out.csv"
    gold_path.write_text(gold)
    out_path.write_text(output)
    return table.compare_csv(str(out_path), str(gold_path), **options)["score"]


@pytest.mark.parametrize("options", KEYED)
def test_gold_scores_full_marks(table, tmp_path, options):
    assert score(table, tmp_path, GOLD, **options) == 1.0


@pytest.mark.parametrize("options", KEYED)
@pytest.mark.parametrize("value", ["inf", "-inf"])
def test_infinity_does_not_match_a_finite_gold(table, tmp_path, options, value):
    infinite = f"k,v\na,{value}\nb,{value}\nc,{value}\n"
    near_miss = "k,v\na,1.4\nb,180\nc,-2\n"
    # Only the key column agrees: the same score as an honest wrong answer.
    assert score(table, tmp_path, infinite, **options) == score(table, tmp_path, near_miss, **options) < 1.0


@pytest.mark.parametrize("options", KEYED)
def test_infinity_matches_the_same_infinity_only(table, tmp_path, options):
    gold = "k,v\na,inf\nb,-inf\n"
    assert score(table, tmp_path, "k,v\na,inf\nb,-inf\n", gold=gold, **options) == 1.0
    assert score(table, tmp_path, "k,v\na,-inf\nb,inf\n", gold=gold, **options) < 1.0
    assert score(table, tmp_path, "k,v\na,1e308\nb,-1e308\n", gold=gold, **options) < 1.0


def test_finite_tolerance_is_unchanged(table):
    rng = np.random.default_rng(0)
    a = rng.normal(size=20000) * 10.0 ** rng.integers(-14, 14, size=20000)
    b = a * (1 + rng.normal(scale=0.02, size=a.size)) + rng.normal(scale=0.01, size=a.size)
    b[::7] = 0.0
    a[::11] = 0.0
    for tol, rel in ((0.01, True), (0.05, True), (0.01, False), (0.5, False)):
        with np.errstate(invalid="ignore", over="ignore"):
            if rel:
                a_zero, b_zero = np.abs(a) < 1e-12, np.abs(b) < 1e-12
                within = np.abs(a - b) <= tol * np.maximum(np.abs(a), np.abs(b))
                upstream = (a_zero & b_zero) | (~a_zero & ~b_zero & within) | (a == b)
            else:
                upstream = (np.abs(a - b) <= np.maximum(1e-9 * np.maximum(np.abs(a), np.abs(b)), tol)) | (a == b)
        assert np.array_equal(table._numbers_close(a, b, tol, rel), upstream)
