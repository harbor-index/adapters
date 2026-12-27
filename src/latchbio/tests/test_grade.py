"""Behaviour of the task verifier (task-template/tests/grade.py)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from latchbio.oracle import TEMPLATE_TESTS_DIR, load_grade_module, synthesize_oracle_answer

from conftest import EVALS

QC = EVALS["evals/qc/QC01_cell_counts.json"]
MULTI = EVALS["evals/multi/eval.json"]
GOOD_QC = {"n_cells": 1500, "stats": {"median_genes": 68.5}}


def run_verifier(
    tmp_path: Path, eval_config: dict, files: dict[str, str], reference: object = "oracle"
) -> tuple[int, str | None, dict]:
    """Run grade.py as the container would and return (exit code, reward, report).

    ``reward`` is ``None`` when no reward file was written. ``reference`` is the
    reference answer shipped next to the config (by default the oracle answer
    for ``eval_config``); ``None`` ships no reference file.
    """
    workspace = tmp_path / "workspace"
    output = tmp_path / "logs"
    workspace.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (workspace / name).write_text(content)
    config = tmp_path / "eval_config.json"
    config.write_text(json.dumps(eval_config))
    reference_file = tmp_path / "reference_answer.json"
    if reference == "oracle":
        reference = synthesize_oracle_answer(eval_config)
    if reference is not None:
        reference_file.write_text(json.dumps(reference))
    proc = subprocess.run(
        [
            sys.executable,
            str(TEMPLATE_TESTS_DIR / "grade.py"),
            "--config", str(config),
            "--reference", str(reference_file),
            "--workspace", str(workspace),
            "--output-dir", str(output),
        ],
        capture_output=True,
        text=True,
    )
    reward_file = output / "reward.txt"
    reward = reward_file.read_text().strip() if reward_file.exists() else None
    report = json.loads((output / "grading.json").read_text())
    return proc.returncode, reward, report


def qc_config() -> dict:
    return {"id": QC["id"], "grader": QC["grader"]}


def test_correct_answer_gets_reward_1(tmp_path):
    code, reward, report = run_verifier(
        tmp_path, qc_config(), {"eval_answer.json": json.dumps(GOOD_QC)}
    )
    assert (code, reward) == (0, "1")
    assert report["passed"] is True and report["graded"] is True
    assert report["grader_results"][0]["type"] == "numeric_tolerance"


def test_answer_within_tolerance_passes_and_outside_fails(tmp_path):
    inside = {"n_cells": 1549, "stats": {"median_genes": 69.4}}
    outside = {"n_cells": 1551, "stats": {"median_genes": 68.5}}
    assert run_verifier(tmp_path / "a", qc_config(), {"eval_answer.json": json.dumps(inside)})[1] == "1"
    assert run_verifier(tmp_path / "b", qc_config(), {"eval_answer.json": json.dumps(outside)})[1] == "0"


def test_asymmetric_tolerance_is_respected(tmp_path):
    # stats.median_genes accepts [66.5, 69.5]: 2 below, 1 above the ground truth.
    low_ok = {"n_cells": 1500, "stats": {"median_genes": 66.6}}
    high_bad = {"n_cells": 1500, "stats": {"median_genes": 69.6}}
    assert run_verifier(tmp_path / "a", qc_config(), {"eval_answer.json": json.dumps(low_ok)})[1] == "1"
    assert run_verifier(tmp_path / "b", qc_config(), {"eval_answer.json": json.dumps(high_bad)})[1] == "0"


@pytest.mark.parametrize(
    "files, expected_error",
    [
        ({}, "no answer file found"),
        ({"eval_answer.json": "{not json"}, "failed to parse"),
        ({"eval_answer.json": "null"}, "JSON null"),
    ],
)
def test_missing_or_unparseable_answers_are_not_passed(tmp_path, files, expected_error):
    code, reward, report = run_verifier(tmp_path, qc_config(), files)
    assert (code, reward) == (0, "0")
    assert report["passed"] is False and report["graded"] is False
    assert expected_error in report["error"]


def test_answer_must_be_a_regular_file(tmp_path):
    """A link, directory or FIFO at the answer path is refused, never followed or read."""
    import os

    good = json.dumps(GOOD_QC)
    for case, make in {
        "link": lambda path: (path.with_name("real.json").write_text(good), path.symlink_to("real.json")),
        "dangling-link": lambda path: path.symlink_to("missing.json"),
        "directory": lambda path: path.mkdir(),
        "fifo": lambda path: os.mkfifo(path),
    }.items():
        base = tmp_path / case
        (base / "workspace").mkdir(parents=True)
        make(base / "workspace" / "eval_answer.json")
        code, reward, report = run_verifier(base, qc_config(), {})
        assert (code, reward) == (0, "0"), case
        assert report["graded"] is False and "cannot read eval_answer.json" in report["error"], case


def test_first_existing_name_wins_even_when_it_cannot_be_read(tmp_path):
    """Upstream takes analysis_output.json when it exists; an unreadable one is not skipped."""
    (tmp_path / "workspace").mkdir()
    (tmp_path / "workspace" / "analysis_output.json").mkdir()
    code, reward, report = run_verifier(tmp_path, qc_config(), {"eval_answer.json": json.dumps(GOOD_QC)})
    assert (code, reward) == (0, "0")
    assert "cannot read analysis_output.json" in report["error"]


def test_oversized_and_non_text_answers_are_refused(tmp_path, monkeypatch):
    grade = load_grade_module()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(grade, "MAX_ANSWER_BYTES", 64)
    (workspace / "eval_answer.json").write_text(json.dumps({"padding": "x" * 200}))
    answer, info = grade.load_answer(workspace)
    assert answer is None and "byte limit" in info["error"]
    (workspace / "eval_answer.json").write_bytes(b"\xff\xfe{}")
    answer, info = grade.load_answer(workspace)
    assert answer is None and "not UTF-8" in info["error"]
    (workspace / "eval_answer.json").write_text(json.dumps(GOOD_QC))
    assert grade.load_answer(workspace)[0] == GOOD_QC


def test_self_check_accepts_the_shipped_config_and_rejects_a_broken_one(tmp_path):
    grade_py = str(TEMPLATE_TESTS_DIR / "grade.py")
    good = tmp_path / "good.json"
    good.write_text(json.dumps(qc_config()))
    reference = tmp_path / "reference.json"
    reference.write_text(json.dumps(GOOD_QC))

    def self_check(config: Path, reference: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, grade_py, "--self-check", "--config", str(config), "--reference", str(reference)],
            capture_output=True,
            text=True,
        )

    assert self_check(good, reference).returncode == 0
    for name, config in {
        "unknown-type": {"id": "x", "grader": {"type": "no_such_grader", "config": {}}},
        "no-grader": {"id": "x"},
    }.items():
        bad = tmp_path / f"{name}.json"
        bad.write_text(json.dumps(config))
        assert self_check(bad, reference).returncode != 0, name
    # The graders must pass the reference answer, or the image build stops.
    wrong = tmp_path / "wrong_reference.json"
    wrong.write_text(json.dumps({"n_cells": 1, "stats": {"median_genes": 1}}))
    proc = self_check(good, wrong)
    assert proc.returncode != 0 and "reference answer does not pass" in proc.stderr
    assert self_check(good, tmp_path / "no_such_reference.json").returncode != 0
    # The self-check grades nothing and writes no reward.
    assert not list(tmp_path.glob("**/reward.txt"))


@pytest.mark.parametrize("answer", ["[1, 2, 3]", '"1500"', "1500", "{}", '{"n_cells": "many"}'])
def test_malformed_answers_fail_without_crashing_the_verifier(tmp_path, answer):
    code, reward, report = run_verifier(tmp_path, qc_config(), {"eval_answer.json": answer})
    assert (code, reward) == (0, "0")
    assert report["passed"] is False


def test_missing_graded_field_fails(tmp_path):
    answer = {"n_cells": 1500}
    assert run_verifier(tmp_path, qc_config(), {"eval_answer.json": json.dumps(answer)})[1] == "0"


def test_analysis_output_json_takes_precedence_like_upstream(tmp_path):
    # latch_eval_tools.harness.utils.ANSWER_FILENAMES checks analysis_output.json first.
    files = {
        "analysis_output.json": json.dumps({"n_cells": 1, "stats": {"median_genes": 1}}),
        "eval_answer.json": json.dumps(GOOD_QC),
    }
    code, reward, report = run_verifier(tmp_path, qc_config(), files)
    assert reward == "0"
    assert report["answer_file"].endswith("analysis_output.json")


def test_graders_list_passes_only_when_every_grader_passes(tmp_path):
    config = {"id": MULTI["id"], "graders": MULTI["graders"]}
    both = {"genes": ["BCAT2", "PPM1K"], "beta": 0.25}
    one = {"genes": ["BCAT2", "PPM1K"], "beta": 0.9}
    code, reward, report = run_verifier(tmp_path / "a", config, {"eval_answer.json": json.dumps(both)})
    assert reward == "1" and len(report["grader_results"]) == 2
    code, reward, report = run_verifier(tmp_path / "b", config, {"eval_answer.json": json.dumps(one)})
    assert reward == "0"
    assert [entry["passed"] for entry in report["grader_results"]] == [True, False]
    assert report["score"] == pytest.approx(0.5)


def test_eval_config_must_define_exactly_one_grader_field():
    grade = load_grade_module()
    with pytest.raises(grade.VerifierError):
        grade.grade_answer({"id": "x"}, {"a": 1})
    with pytest.raises(grade.VerifierError):
        grade.grade_answer({"id": "x", "grader": QC["grader"], "graders": MULTI["graders"]}, {"a": 1})


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"grader": "numeric_tolerance"}, "'grader' is not a grader spec"),
        ({"grader": [QC["grader"]]}, "'grader' is not a grader spec"),
        ({"graders": []}, "malformed entry in 'graders'"),
        ({"graders": MULTI["graders"][0]}, "malformed entry in 'graders'"),
        ({"graders": [MULTI["graders"][0], "numeric_tolerance"]}, "malformed entry in 'graders'"),
    ],
)
def test_a_malformed_grader_field_is_a_verifier_error_that_names_the_field(fields, message):
    grade = load_grade_module()
    with pytest.raises(grade.VerifierError, match=message):
        grade.grade_answer({"id": "x", **fields}, {"a": 1}, {"a": 1})


def test_unknown_grader_type_is_a_verifier_error_not_an_agent_failure():
    grade = load_grade_module()
    with pytest.raises(grade.VerifierError, match="unknown grader type"):
        grade.grade_answer({"id": "x", "grader": {"type": "nope", "config": {}}}, {"a": 1})
    # Not even a missing answer is scored against a config the verifier cannot run.
    with pytest.raises(grade.VerifierError, match="unknown grader type"):
        grade.grade_answer({"id": "x", "grader": {"type": "nope", "config": {}}}, None)


def test_answer_file_lookup_matches_upstream_order():
    assert load_grade_module().ANSWER_FILENAMES == ("analysis_output.json", "eval_answer.json")


# --- Whose failure: a grader that raises --------------------------------------
#
# Upstream records any grader exception as "malformed agent output". The verifier
# scores it 0 only when the same grader passes the task's reference answer;
# otherwise the grader is at fault and no reward may be recorded.

PROBE_REFERENCE = {"value": 1}


def _probe_graders(grade):
    class AlwaysRaises:
        """A defective grader: fails whatever it is given."""

        def evaluate_answer(self, answer, config):
            raise RuntimeError("trusted grader implementation defect")

    class NeedsTrustedResource:
        """A grader whose own resource is missing from the image."""

        def evaluate_answer(self, answer, config):
            raise FileNotFoundError("/opt/reference/markers.tsv")

    class RaisesOnMalformedAnswer:
        """A working grader that does not validate the answer's shape itself."""

        def evaluate_answer(self, answer, config):
            value = answer["value"]  # KeyError or TypeError on a malformed answer
            passed = value == config["expected"]
            return grade.GraderResult(
                passed=passed, metrics={}, reasoning="", agent_answer=answer, score=float(passed)
            )

    class ReadsAnotherField:
        """A working grader over a different answer field; it never raises."""

        def evaluate_answer(self, answer, config):
            passed = isinstance(answer, dict) and answer.get("other") == config["expected"]
            return grade.GraderResult(
                passed=passed,
                metrics={},
                reasoning="judged the field 'other'",
                agent_answer=answer if isinstance(answer, dict) else None,
                score=float(passed),
            )

    return {
        "probe_always_raises": AlwaysRaises,
        "probe_missing_resource": NeedsTrustedResource,
        "probe_raises_on_malformed": RaisesOnMalformedAnswer,
        "probe_reads_another_field": ReadsAnotherField,
    }


@pytest.fixture
def probes(monkeypatch):
    grade = load_grade_module()
    for name, grader in _probe_graders(grade).items():
        monkeypatch.setitem(grade.GRADER_REGISTRY, name, grader)
    return grade


def _probe_config(grader_type: str, multiple: bool) -> dict:
    spec = {"type": grader_type, "config": {"expected": 1}}
    return {"id": "probe", "graders": [spec]} if multiple else {"id": "probe", "grader": spec}


@pytest.mark.parametrize("multiple", [False, True], ids=["grader", "graders"])
@pytest.mark.parametrize("grader_type", ["probe_always_raises", "probe_missing_resource"])
def test_a_failing_grader_is_a_verifier_error_not_an_incorrect_answer(probes, grader_type, multiple):
    config = _probe_config(grader_type, multiple)
    with pytest.raises(probes.VerifierError, match="cannot be attributed to the answer"):
        probes.grade_answer(config, {"valid": "answer"}, PROBE_REFERENCE)
    # Without a reference answer there is nothing to attribute the failure with.
    with pytest.raises(probes.VerifierError, match="no reference answer"):
        probes.grade_answer(config, {"valid": "answer"})
    # The reference check alone, which the image build runs, fails too.
    with pytest.raises(probes.VerifierError, match="raised on the reference answer"):
        probes.check_reference(config, PROBE_REFERENCE)


@pytest.mark.parametrize("multiple", [False, True], ids=["grader", "graders"])
@pytest.mark.parametrize("answer", [{"valid": "answer"}, [1, 2, 3], "1", 1])
def test_a_grader_that_raises_only_on_the_answer_scores_it_zero(probes, answer, multiple):
    config = _probe_config("probe_raises_on_malformed", multiple)
    report = probes.grade_answer(config, answer, PROBE_REFERENCE)
    assert (report["passed"], report["score"], report["outcome"]) == (False, 0.0, "answer_rejected")
    assert "grader_error" in report["grader_results"][0]["metrics"]
    # The same grader still judges well-formed answers normally.
    assert probes.grade_answer(config, {"value": 1}, PROBE_REFERENCE)["outcome"] == "passed"
    assert probes.grade_answer(config, {"value": 2}, PROBE_REFERENCE)["outcome"] == "failed"


# A ``graders`` list: upstream's helper stops at the first grader that raises and
# does not say which one it was. The report has one entry per spec all the same,
# and the raise is recorded against the grader that raised.

PROBE_PAIR_REFERENCE = {"value": 1, "other": 1}


def _probe_pair_config(*grader_types: str) -> dict:
    return {
        "id": "probe",
        "graders": [{"type": name, "config": {"expected": 1}} for name in grader_types],
    }


def _raised_in(report: dict) -> list[bool]:
    return ["grader_error" in entry.get("metrics", {}) for entry in report["grader_results"]]


@pytest.mark.parametrize(
    ("grader_types", "raised"),
    [
        (("probe_reads_another_field", "probe_raises_on_malformed"), [False, True]),
        (("probe_raises_on_malformed", "probe_reads_another_field"), [True, False]),
        (("probe_raises_on_malformed", "probe_raises_on_malformed"), [True, True]),
        (
            ("probe_reads_another_field", "probe_reads_another_field", "probe_raises_on_malformed"),
            [False, False, True],
        ),
        # Upstream's helper stops at the second grader; the third still gets its own result.
        (
            ("probe_reads_another_field", "probe_raises_on_malformed", "probe_reads_another_field"),
            [False, True, False],
        ),
    ],
)
def test_a_raise_in_a_graders_list_is_reported_against_the_grader_that_raised(
    probes, grader_types, raised
):
    config = _probe_pair_config(*grader_types)
    # No "value": the grader that reads it raises KeyError; the other one passes.
    report = probes.grade_answer(config, {"other": 1}, PROBE_PAIR_REFERENCE)
    assert (report["passed"], report["score"], report["outcome"]) == (False, 0.0, "answer_rejected")
    assert "KeyError" in report["grader_error"]
    entries = report["grader_results"]
    assert [entry["type"] for entry in entries] == list(grader_types)
    assert _raised_in(report) == raised
    for entry, did_raise in zip(entries, raised):
        if did_raise:
            assert entry["passed"] is False and "KeyError" in entry["metrics"]["grader_error"]
            assert "Grader raised on the submitted answer" in entry["reasoning"]
        else:
            # The grader that returned keeps its own result.
            assert entry["passed"] is True and entry["reasoning"] == "judged the field 'other'"
    json.dumps(report)  # the report is written as JSON


def test_a_graders_list_that_does_not_raise_is_reported_as_before(probes):
    config = _probe_pair_config("probe_reads_another_field", "probe_raises_on_malformed")
    report = probes.grade_answer(config, {"value": 1, "other": 2}, PROBE_PAIR_REFERENCE)
    assert (report["passed"], report["score"], report["outcome"]) == (False, 0.5, "failed")
    assert "grader_error" not in report
    assert [entry["type"] for entry in report["grader_results"]] == [
        "probe_reads_another_field",
        "probe_raises_on_malformed",
    ]
    assert [entry["passed"] for entry in report["grader_results"]] == [False, True]
    assert probes.grade_answer(config, PROBE_PAIR_REFERENCE, PROBE_PAIR_REFERENCE)["outcome"] == "passed"


def test_a_defective_grader_in_a_graders_list_is_still_a_verifier_error(probes):
    # Where the defective grader sits in the list makes no difference.
    for grader_types in (
        ("probe_reads_another_field", "probe_always_raises"),
        ("probe_always_raises", "probe_reads_another_field"),
    ):
        with pytest.raises(probes.VerifierError, match="cannot be attributed to the answer"):
            probes.grade_answer(_probe_pair_config(*grader_types), {"other": 1}, PROBE_PAIR_REFERENCE)


def test_a_raise_is_not_attributed_to_the_answer_when_the_reference_fails(probes):
    config = _probe_config("probe_raises_on_malformed", multiple=False)
    with pytest.raises(probes.VerifierError, match="reference answer does not pass"):
        probes.grade_answer(config, {"valid": "answer"}, {"value": 2})


def test_outcome_is_reported_for_every_judged_answer(tmp_path):
    cases = {
        "passed": ({"eval_answer.json": json.dumps(GOOD_QC)}, "1"),
        "failed": ({"eval_answer.json": json.dumps({"n_cells": 1, "stats": {"median_genes": 1}})}, "0"),
        "no_answer": ({}, "0"),
    }
    for outcome, (files, reward) in cases.items():
        code, got, report = run_verifier(tmp_path / outcome, qc_config(), files)
        assert (code, got, report["outcome"]) == (0, reward, outcome)


def run_with_probe(
    tmp_path: Path,
    grader_type: str,
    answer: object,
    config: dict | None = None,
    reference: object = PROBE_REFERENCE,
) -> tuple[int, Path, str]:
    """Run grade.py's command line with the probe graders registered.

    Grades with the single grader ``grader_type`` unless ``config`` is given.
    """
    grade_py = TEMPLATE_TESTS_DIR / "grade.py"
    wrapper = tmp_path / "grade_with_probes.py"
    wrapper.write_text(
        "import importlib.util, sys\n"
        f"sys.path.insert(0, {str(Path(__file__).parent)!r})\n"
        f"spec = importlib.util.spec_from_file_location('grade', {str(grade_py)!r})\n"
        "grade = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(grade)\n"
        "from test_grade import _probe_graders\n"
        "grade.GRADER_REGISTRY.update(_probe_graders(grade))\n"
        "sys.exit(grade.main())\n"
    )
    workspace = tmp_path / "workspace"
    output = tmp_path / "logs"
    workspace.mkdir()
    output.mkdir()
    (workspace / "eval_answer.json").write_text(json.dumps(answer))
    (output / "reward.txt").write_text("1\n")  # a stale reward must not survive
    config_file = tmp_path / "eval_config.json"
    config_file.write_text(json.dumps(config or _probe_config(grader_type, multiple=False)))
    reference_file = tmp_path / "reference_answer.json"
    reference_file.write_text(json.dumps(reference))
    proc = subprocess.run(
        [
            sys.executable, str(wrapper),
            "--config", str(config_file), "--reference", str(reference_file),
            "--workspace", str(workspace), "--output-dir", str(output),
        ],
        capture_output=True,
        text=True,
    )
    return proc.returncode, output, proc.stderr


def test_raising_grader_leaves_no_reward_end_to_end(tmp_path):
    grade = load_grade_module()
    code, output, stderr = run_with_probe(tmp_path, "probe_always_raises", {"valid": "answer"})
    assert code == grade.EXIT_VERIFIER_ERROR
    assert not (output / "reward.txt").exists() and not (output / "reward.json").exists()
    report = json.loads((output / "grading.json").read_text())
    assert report["outcome"] == "verifier_error"
    assert "trusted grader implementation defect" in report["error"]
    assert "VERIFIER ERROR, no reward recorded" in stderr


def test_answer_that_makes_a_working_grader_raise_is_scored_zero_end_to_end(tmp_path):
    code, output, _ = run_with_probe(tmp_path, "probe_raises_on_malformed", {"valid": "answer"})
    assert code == 0
    assert (output / "reward.txt").read_text().strip() == "0"
    assert json.loads((output / "grading.json").read_text())["outcome"] == "answer_rejected"


def test_raise_in_a_graders_list_is_scored_zero_and_attributed_end_to_end(tmp_path):
    config = _probe_pair_config("probe_reads_another_field", "probe_raises_on_malformed")
    code, output, _ = run_with_probe(
        tmp_path, "", {"other": 1}, config=config, reference=PROBE_PAIR_REFERENCE
    )
    assert code == 0
    assert (output / "reward.txt").read_text().strip() == "0"
    report = json.loads((output / "grading.json").read_text())
    assert report["outcome"] == "answer_rejected" and "KeyError" in report["grader_error"]
    assert [(entry["type"], entry["passed"]) for entry in report["grader_results"]] == [
        ("probe_reads_another_field", True),
        ("probe_raises_on_malformed", False),
    ]
    assert _raised_in(report) == [False, True]


def test_missing_reference_answer_is_a_verifier_error(tmp_path):
    grade = load_grade_module()
    code, reward, report = run_verifier(
        tmp_path, qc_config(), {"eval_answer.json": json.dumps(GOOD_QC)}, reference=None
    )
    assert (code, reward, report["outcome"]) == (grade.EXIT_VERIFIER_ERROR, None, "verifier_error")


# --- An answer file cannot turn a judged answer into a verifier failure --------
#
# JSON nested hundreds of levels deep parses, and the graders judge it, but it
# cannot be copied into the report. A file of small objects needs about a
# hundred times its size in memory. Neither may end the run without a reward.


def _deep(kind: str, depth: int) -> str:
    return "[" * depth + "]" * depth if kind == "lists" else '{"k":' * depth + "1" + "}" * depth


@pytest.mark.parametrize("depth", [600, 5000])
@pytest.mark.parametrize("kind", ["lists", "objects"])
def test_a_deeply_nested_answer_is_judged_and_left_out_of_the_report(tmp_path, kind, depth):
    answer = '{"n_cells": ' + _deep(kind, depth) + ', "stats": {"median_genes": 68.5}}'
    code, reward, report = run_verifier(tmp_path, qc_config(), {"eval_answer.json": answer})
    assert (code, reward, report["outcome"]) == (0, "0", "failed")
    (entry,) = report["grader_results"]
    assert entry["passed"] is False and "RecursionError" in entry["report_error"]
    assert "agent_answer" not in entry


def test_a_deeply_nested_answer_that_is_not_an_object_is_judged(tmp_path):
    code, reward, report = run_verifier(tmp_path, qc_config(), {"eval_answer.json": _deep("lists", 900)})
    assert (code, reward) == (0, "0")
    assert report["outcome"] in ("failed", "answer_rejected")


def test_the_verdict_does_not_depend_on_the_report(tmp_path):
    # A correct answer with a field no grader reads, nested too deeply to report.
    answer = json.dumps(GOOD_QC)[:-1] + ', "notes": ' + _deep("lists", 600) + "}"
    code, reward, report = run_verifier(tmp_path, qc_config(), {"eval_answer.json": answer})
    assert (code, reward, report["outcome"]) == (0, "1", "passed")
    assert "report_error" in report["grader_results"][0]


def test_a_deeply_nested_answer_in_a_graders_list_is_judged(tmp_path):
    config = _probe_pair_config("probe_reads_another_field", "probe_raises_on_malformed")
    answer = json.loads('{"other": 1, "value": ' + _deep("lists", 400) + "}")
    code, output, _ = run_with_probe(tmp_path, "", answer, config=config, reference=PROBE_PAIR_REFERENCE)
    assert code == 0
    assert (output / "reward.txt").read_text().strip() == "0"
    report = json.loads((output / "grading.json").read_text())
    assert report["outcome"] == "failed"
    assert [entry["passed"] for entry in report["grader_results"]] == [True, False]


def test_a_result_that_cannot_be_serialised_keeps_its_verdict(probes, monkeypatch):
    class ReturnsACyclicResult:
        def evaluate_answer(self, answer, config):
            metrics: dict = {}
            metrics["self"] = metrics
            return probes.GraderResult(
                passed=True, metrics=metrics, reasoning="judged", agent_answer=answer, score=1.0
            )

    monkeypatch.setitem(probes.GRADER_REGISTRY, "probe_cyclic_result", ReturnsACyclicResult)
    report = probes.grade_answer(_probe_config("probe_cyclic_result", multiple=False), {"value": 1}, {"value": 1})
    assert (report["passed"], report["score"], report["outcome"]) == (True, 1.0, "passed")
    (entry,) = report["grader_results"]
    assert entry["type"] == "probe_cyclic_result" and entry["passed"] is True
    assert entry["reasoning"] == "judged" and "report_error" in entry
    json.dumps(report)


def test_an_answer_over_the_size_limit_is_scored_zero_end_to_end(tmp_path):
    grade = load_grade_module()
    # Parsed JSON needs far more memory than its text; the limit has to leave the
    # verifier (2048 MB in task.toml) a wide margin.
    assert grade.MAX_ANSWER_BYTES == 1024 * 1024
    padding = "x" * (grade.MAX_ANSWER_BYTES - len(json.dumps(GOOD_QC)) - len(', "p": ""'))
    at_limit = json.dumps(GOOD_QC)[:-1] + ', "p": "' + padding + '"}'
    assert len(at_limit) == grade.MAX_ANSWER_BYTES
    code, reward, report = run_verifier(tmp_path / "at", qc_config(), {"eval_answer.json": at_limit})
    assert (code, reward, report["outcome"]) == (0, "1", "passed")
    code, reward, report = run_verifier(
        tmp_path / "over", qc_config(), {"eval_answer.json": at_limit[:-2] + 'x"}'}
    )
    assert (code, reward, report["outcome"]) == (0, "0", "no_answer")
    assert "byte limit" in report["error"]


def test_small_objects_up_to_the_size_limit_are_judged(tmp_path):
    grade = load_grade_module()
    body = ('{"":0},' * ((grade.MAX_ANSWER_BYTES - 32) // 7))[:-1]
    code, reward, report = run_verifier(
        tmp_path, qc_config(), {"eval_answer.json": '{"n_cells": [' + body + "]}"}
    )
    assert (code, reward, report["outcome"]) == (0, "0", "failed")
