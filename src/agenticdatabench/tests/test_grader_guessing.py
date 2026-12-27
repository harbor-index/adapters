"""The grader must not give full marks to an output that doesn't answer the question.

Upstream v1.2.3 closed the padded-column and blank-chart cases. table.py and ml.py carry two
more fixes: many guesses in one row (merged upstream in AgenticDataBench#9), and one correct
row repeated (AgenticDataBench#10).
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

import pytest

pytest.importorskip("pandas")
pytest.importorskip("sklearn")

METRICS = pathlib.Path(__file__).parents[1] / "src/agenticdatabench/task-template/tests/metrics"
GUESSES = [f"{i / 100:.2f}" for i in range(-100, 101)]


def load(name):
    # On its own, in a stand-in package, so metrics/__init__.py does not run.
    pkg = types.ModuleType("adb_guessing")
    pkg.__path__ = [str(METRICS)]
    sys.modules["adb_guessing"] = pkg
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ in the template
    try:
        spec = importlib.util.spec_from_file_location(f"adb_guessing.{name}", METRICS / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = before


@pytest.fixture
def score(tmp_path):
    def run(function, output, gold, **options):
        (tmp_path / "output.csv").write_text(output)
        (tmp_path / "gold.csv").write_text(gold)
        return function(str(tmp_path / "output.csv"), str(tmp_path / "gold.csv"), **options)["score"]

    return run


def test_a_column_of_guesses_scores_zero(score):
    grid = "value\n" + "\n".join(GUESSES) + "\n"
    assert score(load("table").compare_csv, grid, "correlation\n-0.0777\n") == 0


def test_a_row_of_guesses_scores_zero(score):
    row = ",".join(f"c{i}" for i in range(len(GUESSES))) + "\n" + ",".join(GUESSES) + "\n"
    for options in ({}, {"ignore_order": False}, {"key_columns": []}):
        assert score(load("table").compare_csv, row, "correlation\n-0.0777\n", **options) == 0


def test_a_renamed_column_with_a_few_extra_ones_still_scores(score):
    assert score(load("table").compare_csv, "metric,n,accuracy\ntest,120,0.6989\n", "value\n0.6989\n") == 1


def test_a_csv_without_a_final_newline_scores(score):
    assert score(load("table").compare_csv, "value\n1.5\n2.5", "value\n1.5\n2.5\n") == 1


def test_a_repeated_row_does_not_hide_missing_ones(score):
    gold = "metric,value\na,1.0\nb,2.0\nc,3.0\nd,4.0\n"
    options = dict(matched_columns=["metric"], calculate_columns=["value"], metric="mse", lower_bound=0, upper_bound=0.01)
    compare_model = load("ml").compare_model
    assert score(compare_model, "metric,value\n" + "a,1.0\n" * 20, gold, **options) == 0.25
    assert score(compare_model, gold + "d,4.0\n", gold, **options) == 1
