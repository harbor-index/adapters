"""The original-side runner's rule for a grader that raises (parity/run_original.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

from latchbio.oracle import load_grade_module

from conftest import EVALS

SCRIPT = Path(__file__).resolve().parents[1] / "parity" / "run_original.py"
QC = EVALS["evals/qc/QC01_cell_counts.json"]
MULTI = EVALS["evals/multi/eval.json"]


def load_runner():
    spec = importlib.util.spec_from_file_location("latchbio_parity_run_original", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_working_graders_are_not_at_fault():
    runner = load_runner()
    # The graders pass the reference answer, so a raise on an agent's answer is the answer's.
    assert runner.grader_fault(SimpleNamespace(raw=QC)) is None
    assert runner.grader_fault(SimpleNamespace(raw=MULTI)) is None


def test_a_grader_that_fails_its_reference_answer_is_at_fault(monkeypatch):
    class Defective:
        def evaluate_answer(self, answer, config):
            raise RuntimeError("trusted grader implementation defect")

    grade = load_grade_module()
    monkeypatch.setitem(grade.GRADER_REGISTRY, "numeric_tolerance", Defective)
    # run_eval records such an attempt as a harness error, not as an incorrect answer.
    fault = load_runner().grader_fault(SimpleNamespace(raw=QC))
    assert fault is not None and "trusted grader implementation defect" in fault
