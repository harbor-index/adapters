"""compare_image (tests/metrics/image.py) grades the chart the task asks for.

Upstream's pixel check looked for the gold file's name (result.png) among the
agent's outputs, so the task's own file (output.png) was never opened and a
byte-for-byte copy of the reference chart scored 0 there. Its plot-data check
then scored the .json/.npy that plot_process writes, so a chart whose image was
never saved could still pass. The vendored image.py pairs the output with its
gold file directly and scores a missing chart 0.

Runs with the dev group, which has the verifier's versions of the packages.
"""

from __future__ import annotations

import importlib.util
import pathlib
import shutil
import sys

import pytest

pytest.importorskip("PIL")
pytest.importorskip("cv2")
matplotlib = pytest.importorskip("matplotlib")
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

TEMPLATE = pathlib.Path(__file__).parents[1] / "src/agenticdatabench/task-template"
KEYS = ["type", "graph_title", "x_label", "y_label"]


def _load(path: pathlib.Path, name: str):
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ in the template
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        sys.dont_write_bytecode = before


@pytest.fixture(scope="module")
def grader():
    return _load(TEMPLATE / "tests/metrics/image.py", "adb_image_grader")


@pytest.fixture(scope="module")
def helper():
    # The plot helper the agent calls (environment/image.py).
    return _load(TEMPLATE / "environment/image.py", "adb_plot_helper").Plotprocess


def _chart(helper, path: pathlib.Path, save_png: bool = True) -> None:
    """Draw a scatter plot the way the instruction asks: plot_process, then save."""
    fig, ax = plt.subplots(figsize=(4, 3))
    ax.scatter([1, 2, 3, 4], [2, 1, 4, 3])
    ax.set_title("Climate vs Intensity")
    ax.set_xlabel("x")
    ax.set_ylabel("y")
    helper.plot_process(fig, str(path))
    if save_png:
        fig.savefig(path)
    plt.close(fig)


@pytest.fixture
def gold(helper, tmp_path):
    d = tmp_path / "gold"
    d.mkdir()
    _chart(helper, d / "result.png")
    return d / "result.png"


def test_a_copy_of_the_reference_chart_passes_without_plot_data(grader, gold, tmp_path):
    out = tmp_path / "work" / "output.png"
    out.parent.mkdir()
    shutil.copy2(gold, out)  # the image only: no output.json or output.npy

    result = grader.compare_image(str(out), str(gold), calculate_columns=KEYS)

    assert result["score"] == 1.0
    assert result["img"] is True


def test_plot_data_without_the_chart_scores_zero(grader, helper, gold, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    _chart(helper, work / "output.png", save_png=False)
    assert (work / "output.json").exists() and (work / "output.npy").exists()

    result = grader.compare_image(str(work / "output.png"), str(gold), calculate_columns=KEYS)

    assert result["score"] == 0.0
    assert "'output.png' does not exist" in result["errors"][0]


def test_a_redrawn_chart_with_its_plot_data_passes(grader, helper, gold, tmp_path):
    # What an agent that follows the instruction produces: its own drawing of the
    # same plot (not pixel-identical to the reference) plus the helper's data files.
    work = tmp_path / "work"
    work.mkdir()
    fig, ax = plt.subplots(figsize=(6, 5))
    ax.scatter([1, 2, 3, 4], [2, 1, 4, 3])
    ax.set_title("Climate vs Intensity")
    ax.set_xlabel("x")
    ax.set_ylabel("y")
    helper.plot_process(fig, str(work / "output.png"))
    fig.savefig(work / "output.png")
    plt.close(fig)

    result = grader.compare_image(str(work / "output.png"), str(gold), calculate_columns=KEYS)

    assert result["img"] is False  # the pixels differ, so the data check decides
    assert result["score"] == 1.0


def test_an_unreadable_chart_scores_zero_without_ending_grading(grader, helper, gold, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    _chart(helper, work / "output.png", save_png=False)
    (work / "output.png").write_bytes(b"")  # an empty file under the chart's name

    result = grader.compare_image(str(work / "output.png"), str(gold), calculate_columns=KEYS)

    assert result["score"] == 0.0
    assert "unreadable" in result["errors"][0]
