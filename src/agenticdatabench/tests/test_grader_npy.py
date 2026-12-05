"""The grader must not run code from an agent-written .npy (tests/metrics/image.py)."""

from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

import numpy as np
import pytest

IMAGE_PY = (
    pathlib.Path(__file__).parents[1]
    / "src/agenticdatabench/task-template/tests/metrics/image.py"
)


@pytest.fixture(scope="module")
def image():
    # Only the .npy helpers are exercised; stub the image libraries the module imports.
    stubs = {"cv2": types.ModuleType("cv2"), "PIL": types.ModuleType("PIL"),
             "fuzzywuzzy": types.ModuleType("fuzzywuzzy")}
    stubs["PIL"].Image = None
    stubs["fuzzywuzzy"].fuzz = None
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location("adb_image_metric", IMAGE_PY)
        mod = importlib.util.module_from_spec(spec)
        before, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ in the template
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.dont_write_bytecode = before
        yield mod
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


class _Touch:
    def __init__(self, path):
        self.path = path

    def __reduce__(self):
        return (pathlib.Path.touch, (pathlib.Path(self.path),))


def test_crafted_npy_runs_no_code_and_scores_zero(image, tmp_path):
    marker = tmp_path / "ran"
    evil = tmp_path / "output.npy"
    np.save(evil, np.array({"subplot_0": _Touch(marker)}, dtype=object), allow_pickle=True)
    gold = tmp_path / "result.npy"
    np.save(gold, np.array({"subplot_0": [np.arange(3.0)]}, dtype=object), allow_pickle=True)

    result = image.ImageTest.test_numpy(result_np=str(evil), gold_np=str(gold))

    assert result["score"] == 0.0
    assert "not allowed" in result["errors"][0]
    assert image._npy_subplot_keys(str(evil)) is None
    assert not marker.exists()


def test_plotprocess_npy_loads_as_np_load_does(image, tmp_path):
    # Plotprocess.plot_process saves a dict of per-subplot lists of arrays.
    path = tmp_path / "output.npy"
    data = {"subplot_0": [np.arange(5.0), np.array([1, 2, 3])], "subplot_1": [np.float64(0.5)]}
    np.save(path, np.array(data, dtype=object), allow_pickle=True)

    loaded = image.load_untrusted_npy(str(path)).item()

    expected = np.load(path, allow_pickle=True).item()
    assert loaded.keys() == expected.keys()
    for key in expected:
        for a, b in zip(loaded[key], expected[key]):
            np.testing.assert_array_equal(a, b)
    assert image._npy_subplot_keys(str(path)) == {"subplot_0", "subplot_1"}


def test_plain_array_npy_needs_no_pickle(image, tmp_path):
    path = tmp_path / "plain.npy"
    np.save(path, np.arange(4))
    np.testing.assert_array_equal(image.load_untrusted_npy(str(path)), np.arange(4))
