import json

import pytest

from conftest import verifier_module
from mmstar.upstream import score_prediction

# (response, answer, expected) under MMStar_eval's rule.
CASES = [
    ("B", "B", True),
    ("b", "B", True),
    ("  B\n", "B", True),
    ("B. The suitcase is beneath the cat.", "B", True),
    ("(C)", "C", True),
    ("Option D", "D", True),
    ("The answer is A.", "A", True),
    ("the answer is (A)", "A", False),
    ("Answer: B", "B", False),
    ("The correct option is B.", "B", False),
    ("", "A", False),
    ("Failed to obtain answer via API. ", "A", False),
    ("C", "B", False),
    ("option", "A", False),
    ("(", "A", False),
]


@pytest.fixture(scope="module")
def ours():
    return verifier_module()


@pytest.mark.parametrize("response,answer,expected", CASES)
def test_rule(ours, response, answer, expected):
    assert ours.score_prediction(response, answer) is expected
    # The verifier and the adapter package carry the same rule.
    assert score_prediction(response, answer) is expected


@pytest.mark.parametrize("letter", "ABCD")
def test_oracle_line_scores_one(ours, letter):
    assert ours.score_prediction(f"{letter}\n", letter)


def test_main_missing_and_present(ours, tmp_path, monkeypatch):
    (tmp_path / "config.json").write_text(json.dumps({"task_id": "t", "answer": "C"}))
    monkeypatch.setattr(ours, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(ours, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(ours, "RESPONSE_PATH", tmp_path / "response.txt")

    ours.main()
    assert (tmp_path / "logs" / "reward.txt").read_text() == "0"
    assert json.loads((tmp_path / "logs" / "details.json").read_text())["response_found"] is False

    (tmp_path / "response.txt").write_text("C\n")
    ours.main()
    assert (tmp_path / "logs" / "reward.txt").read_text() == "1"
    assert not (tmp_path / "logs" / "reward.json").exists()
