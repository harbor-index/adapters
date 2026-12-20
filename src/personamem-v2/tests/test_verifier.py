import json

import pytest

GT = {
    "persona_id": "7",
    "query_index": 2,
    "options": {"A": "wrong 1", "B": "right", "C": "wrong 2", "D": "wrong 3"},
    "correct_answer": "right",
    "correct_letter": "B",
    "pref_type": "neutral_preferences",
}


# Expected values follow upstream's extract_final_answer, including its quirks.
@pytest.mark.parametrize(
    "response, letter",
    [
        ("Final Answer: B", "B"),
        ("final answer: c", "C"),
        ("FINAL ANSWER:d", "D"),
        ("Reasoning first.\n\nFinal Answer: A\n", "A"),
        ("$\\boxed{D}$", "D"),
        ("\\boxed{b}", "B"),
        ("The answer is C.", "C"),
        ("the final answer is \\boxed{A}", "A"),
        ("B.", "B"),
        # upstream does not accept a bare letter or a parenthesized one
        ("B", ""),
        ("(B)", ""),
        ("", ""),
        # the placeholder itself is not an answer
        ("Final Answer: [Letter]", ""),
        # pattern order: "final answer:" beats a trailing "X."
        ("I lean to B.\nFinal Answer: C", "C"),
        # pattern order: "$\boxed{}$" beats an earlier bare "\boxed{}"
        ("\\boxed{A} then $\\boxed{B}$", "B"),
        # upstream quirk: "answer:" grabs the next letter even inside a word
        ("Answer: The best is B", "T"),
    ],
)
def test_extract_letter_matches_upstream_behavior(verifier, response, letter):
    assert verifier.extract_letter(response) == letter


@pytest.mark.parametrize(
    "response, reward",
    [
        ("Final Answer: B", 1.0),
        ("Final Answer: b", 1.0),
        ("Final Answer: A", 0.0),
        ("Final Answer: E", 0.0),
        ("B", 0.0),
        ("", 0.0),
    ],
)
def test_grade(verifier, response, reward):
    result = verifier.grade(GT, response)
    assert result["reward"] == reward
    assert result["correct"] is (reward == 1.0)
    assert result["correct_letter"] == "B"


def test_grade_compares_option_text_not_letter(verifier):
    gt = dict(GT, correct_letter="B", options=dict(GT["options"], B="something else"))
    assert verifier.grade(gt, "Final Answer: B")["reward"] == 0.0


def test_load_response_statuses(verifier, tmp_path):
    path = tmp_path / "answer.txt"
    assert verifier.load_response(path) == ("missing", "")
    path.write_text("  \n")
    assert verifier.load_response(path)[0] == "empty"
    path.write_bytes(b"Final Answer: B \xff\n")
    status, text = verifier.load_response(path)
    assert status == "ok" and text.startswith("Final Answer: B")


@pytest.mark.parametrize("answer, reward", [("Final Answer: B\n", 1.0), ("Final Answer: D\n", 0.0), (None, 0.0)])
def test_main_writes_reward_files(verifier, tmp_path, monkeypatch, answer, reward):
    gt_path = tmp_path / "ground_truth.json"
    gt_path.write_text(json.dumps(GT))
    answer_path = tmp_path / "answer.txt"
    if answer is not None:
        answer_path.write_text(answer)
    log_dir = tmp_path / "logs"
    monkeypatch.setattr(verifier, "GROUND_TRUTH_PATH", gt_path)
    monkeypatch.setattr(verifier, "ANSWER_PATH", answer_path)
    monkeypatch.setattr(verifier, "LOG_DIR", log_dir)

    verifier.main()

    assert json.loads((log_dir / "reward.json").read_text()) == {"reward": reward}
    assert float((log_dir / "reward.txt").read_text()) == reward
    details = json.loads((log_dir / "grading_details.json").read_text())
    assert details["answer_status"] == ("missing" if answer is None else "ok")
    assert details["persona_id"] == "7" and details["query_index"] == 2
