import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from spatialviz_bench import source
from spatialviz_bench.adapter import SpatialVizBenchAdapter, task_id
from spatialviz_bench.parity_agent import MAX_RETRIES, call_original
from spatialviz_bench.prompt import ANSWER_PATH, IMAGE_PATH, original_prompt, render_instruction, split_instruction

TESTS_TEMPLATE = Path(source.__file__).parent / "task-template" / "tests"
OPTIONS = "ABCD"


def load_grade():
    spec = importlib.util.spec_from_file_location("spatialviz_grade", TESTS_TEMPLATE / "grade.py")
    grade = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(grade)
    return grade


@pytest.fixture(scope="module")
def questions():
    return source.load_questions()


@pytest.fixture(scope="module")
def grade():
    return load_grade()


def oracle_reply(answer: str) -> str:
    return f"<think>The reference answer of the benchmark.</think>\n<answer>{answer}</answer>\n"


def test_evaluate_is_the_pinned_original():
    assert hashlib.sha256((TESTS_TEMPLATE / "evaluate.py").read_bytes()).hexdigest() == source.UPSTREAM_EVALUATE_SHA256


def test_release_has_one_image_per_question_and_unique_task_ids(questions):
    assert len(questions) == 1180
    assert all(question.image_png.startswith(b"\x89PNG") for question in questions)
    assert len({task_id(question.record) for question in questions}) == 1180


def expected_original_text(record: dict) -> str:
    """evaluate.py format_input_text for the default choice prompt, written out by hand."""
    template = (
        "You should first provide a reasoning process, then provide a single option (A, B, C or D) as the final "
        "answer. The reasoning process and the answer are enclosed within <think></think> and <answer></answer> "
        "tags respectively."
    )
    choices = "\n".join(f"{label}. {choice}" for label, choice in zip(OPTIONS, record["Choices"]))
    return f"{template}\nQuestion: {record['Question'].strip()}\nChoices: {choices}"


def test_instruction_is_the_original_text_and_round_trips(questions):
    evaluate = source.load_evaluate()
    for question in questions:
        spec, text = original_prompt(evaluate, question.record)
        assert spec["name"] == "choice_reasoning_tagged"
        assert text == expected_original_text(question.record)
        instruction = render_instruction(text)
        assert (
            instruction
            == f"{text}\n\nThe image for this question is at `{IMAGE_PATH}`. Write your complete reply to `{ANSWER_PATH}`.\n"
        )
        assert split_instruction(instruction) == text


def test_reference_reply_scores_1_and_every_other_option_scores_0(questions, grade):
    for question in questions:
        record = question.record
        assert grade.score(record, oracle_reply(record["Answer"]))[:2] == (1, 1)
        for option in OPTIONS.replace(record["Answer"], ""):
            assert grade.score(record, oracle_reply(option))[:2] == (0, 1)


def test_original_extraction_rules_apply(questions, grade):
    record = next(question.record for question in questions if question.record["Answer"] == "B")
    assert grade.score(record, "B")[0] == 1
    assert grade.score(record, "<answer>A or B</answer>")[0] == 0
    assert grade.score(record, "")[0] == 0
    # With the tail fallback off, a bare letter at the end of free text is not an answer.
    assert grade.score(record, "Looking at the image carefully.\nB\n")[0] == 0


def run_grade(tmp_path, record, answer_path):
    tests_dir = tmp_path / "tests"
    (tests_dir / task_id(record)).mkdir(parents=True, exist_ok=True)
    (tests_dir / task_id(record) / "question.json").write_text(json.dumps(record), encoding="utf-8")
    reward_file, report_file = tmp_path / "reward.txt", tmp_path / "report.json"
    reward_file.unlink(missing_ok=True)
    subprocess.run(
        [
            sys.executable,
            str(TESTS_TEMPLATE / "grade.py"),
            "--answer",
            str(answer_path),
            "--tests-dir",
            str(tests_dir),
            "--reward-file",
            str(reward_file),
            "--report-file",
            str(report_file),
        ],
        check=True,
    )
    reward = reward_file.read_text() if reward_file.exists() else None
    return reward, json.loads(report_file.read_text())["status"]


def test_missing_or_unreadable_reply_scores_0(questions, tmp_path):
    record = questions[0].record
    assert run_grade(tmp_path, record, tmp_path / "answer.txt") == ("0\n", "missing_answer")
    (tmp_path / "answer_dir").mkdir()
    assert run_grade(tmp_path, record, tmp_path / "answer_dir") == ("0\n", "missing_answer")
    invalid_utf8 = tmp_path / "invalid.txt"
    invalid_utf8.write_bytes(b"\xff<answer>" + record["Answer"].encode() + b"</answer>")
    assert run_grade(tmp_path, record, invalid_utf8) == ("1\n", "scored")


def test_the_original_failed_call_marker_scores_0(questions, tmp_path, grade):
    record = questions[0].record
    assert grade.score(record, "Failed!!!")[:2] == (0, 0)
    marker = tmp_path / "marker.txt"
    marker.write_text("Failed!!!", encoding="utf-8")
    assert run_grade(tmp_path, record, marker) == ("0\n", "failed_call_marker")


def test_a_reply_file_over_10_mb_scores_0(questions, tmp_path, grade):
    record = questions[0].record
    reply = oracle_reply(record["Answer"])
    at_limit = tmp_path / "at_limit.txt"
    at_limit.write_text(reply + " " * (grade.REPLY_SIZE_LIMIT_BYTES - len(reply)), encoding="utf-8")
    assert run_grade(tmp_path, record, at_limit) == ("1\n", "scored")
    over_limit = tmp_path / "over_limit.txt"
    over_limit.write_text(reply + " " * (grade.REPLY_SIZE_LIMIT_BYTES + 1 - len(reply)), encoding="utf-8")
    assert run_grade(tmp_path, record, over_limit) == ("0\n", "reply_too_large")


def score_with_one_second_limit(record, reply):
    # A fresh single-threaded interpreter, since grade.py forks; the subprocess timeout catches a hang.
    script = (
        "import importlib.util, json, sys\n"
        "spec = importlib.util.spec_from_file_location('spatialviz_grade', sys.argv[1])\n"
        "grade = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(grade)\n"
        "record, reply = json.load(sys.stdin)\n"
        "try:\n"
        "    print(json.dumps(grade.score_within_limit(record, reply, limit_sec=1)))\n"
        "except RuntimeError:\n"
        "    print(json.dumps('grader_error'))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script, str(TESTS_TEMPLATE / "grade.py")],
        input=json.dumps([record, reply]),
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return json.loads(completed.stdout.splitlines()[-1])


def test_a_reply_that_grades_too_slowly_scores_0(questions):
    record = questions[0].record
    assert score_with_one_second_limit(record, oracle_reply(record["Answer"]))[:2] == [1, 1]
    # Without a limit this reply takes over 10 s of CPU: the original's first pattern backtracks over the newlines.
    assert score_with_one_second_limit(record, "<answer>" + "\n" * 3000) is None
    # Any other failure in the grading process is a grader error, not a 0.
    assert score_with_one_second_limit({}, "<answer>A</answer>") == "grader_error"


class FakeGetResponse:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome, None


def no_sleep(seconds):
    return None


def test_call_sends_the_original_arguments_once_on_success():
    get_response = FakeGetResponse(["<answer>A</answer>"])
    response, attempts = call_original(
        get_response, "key", "https://endpoint/v1", "openai/model", "/x/image.png", "text", no_sleep
    )
    assert response == "<answer>A</answer>"
    assert attempts == [{"status": "ok"}]
    assert get_response.calls == [("key", "https://endpoint/v1", "openai/model", "/x/image.png", "text")]


def test_call_retries_errors_and_non_string_replies_up_to_three_times():
    get_response = FakeGetResponse([RuntimeError("boom"), object(), RuntimeError("boom")])
    response, attempts = call_original(get_response, "k", "u", "m", "i.png", "t", no_sleep)
    assert response is None
    assert [attempt["status"] for attempt in attempts] == ["error"] * MAX_RETRIES
    assert len(get_response.calls) == MAX_RETRIES

    get_response = FakeGetResponse([RuntimeError("boom"), "<answer>B</answer>"])
    response, attempts = call_original(get_response, "k", "u", "m", "i.png", "t", no_sleep)
    assert response == "<answer>B</answer>"
    assert [attempt["status"] for attempt in attempts] == ["error", "ok"]


def test_call_does_not_retry_an_empty_non_string_reply():
    for empty in (None, [], 0):
        get_response = FakeGetResponse([empty])
        response, attempts = call_original(get_response, "k", "u", "m", "i.png", "t", no_sleep)
        assert response is None
        assert [attempt["status"] for attempt in attempts] == ["no_reply"]
        assert len(get_response.calls) == 1


def test_generated_task_carries_the_image_answer_and_original_text(questions, tmp_path):
    question = questions[0]
    one_id = task_id(question.record)
    SpatialVizBenchAdapter(tmp_path, task_ids=[one_id]).run()
    task_dir = tmp_path / one_id
    assert (task_dir / "environment" / one_id / "image.png").read_bytes() == question.image_png
    _, text = original_prompt(source.load_evaluate(), question.record)
    assert (task_dir / "instruction.md").read_text(encoding="utf-8") == render_instruction(text)
    assert json.loads((task_dir / "tests" / one_id / "question.json").read_text(encoding="utf-8")) == question.record
    assert f"<answer>{question.record['Answer']}</answer>" in (task_dir / "solution" / "solve.sh").read_text()
    assert "{" not in (task_dir / "task.toml").read_text().replace("{ name", "")
    assert question.record["Explanation"] not in (task_dir / "instruction.md").read_text()


def test_docker_build_contexts_differ_only_inside_task_named_directories(questions, tmp_path):
    """Docker may reuse a same-path file from an earlier build context; only identical files may share a path."""
    records = [question.record for question in questions if question.record["Task"] == "2DRotation"][:6]
    ids = [task_id(record) for record in records]
    SpatialVizBenchAdapter(tmp_path, task_ids=ids).run()
    for context in ("environment", "tests"):
        shared = {}
        for one_id in ids:
            context_dir = tmp_path / one_id / context
            for path in context_dir.rglob("*"):
                relative = path.relative_to(context_dir)
                if path.is_file() and relative.parts[0] != one_id:
                    shared.setdefault(relative, set()).add(path.read_bytes())
            assert sorted(child.name for child in context_dir.iterdir() if child.is_dir()) == [one_id]
        assert shared and all(len(contents) == 1 for contents in shared.values())
