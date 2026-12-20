"""compare_json_normalized (tests/metrics/myjson.py) must not give NaN or an infinity full marks.

json.load accepts NaN and Infinity. For a [bound1, bound2] range, upstream up to v1.2.1
clipped (value - bound1) / (bound2 - bound1) to [0, 1]: NaN came out of the clip as 1.0, and
an infinity passed the "beyond the better bound" check. Upstream's aec7134 (v1.2.1) scores a
non-finite value 0, and the vendored myjson.py is that version.

Runs with the dev group, which has the verifier's versions of the packages.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

import pytest

METRICS = pathlib.Path(__file__).parents[1] / "src/agenticdatabench/task-template/tests/metrics"
RANGE = {"acc": [0.8, 0.9]}  # higher is better, scored linearly between the bounds


@pytest.fixture(scope="module")
def myjson():
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ in the template
    try:
        spec = importlib.util.spec_from_file_location("adb_myjson_under_test", METRICS / "myjson.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.dont_write_bytecode = before


def score(myjson, tmp_path, text: str, thresholds=RANGE) -> float:
    out = tmp_path / "output.json"
    out.write_text(text)
    return myjson.compare_json_normalized(str(out), thresholds=thresholds)["score"]


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize("thresholds", [RANGE, {"acc": [0.9, 0.8]}], ids=["higher", "lower"])
def test_a_non_finite_value_scores_0(myjson, tmp_path, value, thresholds):
    assert score(myjson, tmp_path, f'{{"acc": {value}}}', thresholds) == 0.0


def test_finite_values_are_scored_as_before(myjson, tmp_path):
    assert score(myjson, tmp_path, json.dumps({"acc": 0.95})) == 1.0
    assert score(myjson, tmp_path, json.dumps({"acc": 0.85})) == pytest.approx(0.5)
    assert score(myjson, tmp_path, json.dumps({"acc": 0.5})) == 0.0
